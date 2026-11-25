"""Reading reviews, and turning accepted invitations into reviewers (no access checks:
callers have loaded the version through access, or are accepting an invitation).

Kept apart from service.py so the specs and sharing modules can use these without
importing the review actions, which build on both.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reviews.models import SpecReview, SpecReviewInvitee, SpecReviewReviewer
from app.modules.reviews.schemas import PersonRead, ReviewRead
from app.modules.sharing.models import Invitation
from app.modules.specs.models import SpecVersion
from app.modules.users.models import User


def version_path(spec_id: uuid.UUID, number: int) -> str:
    """The version's page in the app."""
    return f"/specs/{spec_id}/versions/{number}"


async def people(db: AsyncSession, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, PersonRead]:
    if not user_ids:
        return {}
    users = (await db.scalars(select(User).where(User.id.in_(user_ids)))).all()
    return {
        user.id: PersonRead(
            user_id=user.id, name=user.name, email=user.email, image_url=user.image_url
        )
        for user in users
    }


async def version_reviews(db: AsyncSession, version_id: uuid.UUID) -> list[ReviewRead]:
    """The version's reviews, oldest first (the last one may still be open)."""
    reviews = (
        await db.scalars(
            select(SpecReview)
            .where(SpecReview.version_id == version_id)
            .order_by(SpecReview.created_at)
        )
    ).all()
    if not reviews:
        return []
    picked = (
        await db.execute(
            select(SpecReviewReviewer.review_id, SpecReviewReviewer.user_id).where(
                SpecReviewReviewer.review_id.in_([review.id for review in reviews])
            )
        )
    ).all()
    invited = (
        await db.execute(
            select(SpecReviewInvitee.review_id, Invitation.email)
            .join(Invitation, Invitation.id == SpecReviewInvitee.invitation_id)
            .where(
                SpecReviewInvitee.review_id.in_([review.id for review in reviews]),
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > datetime.now(UTC),
            )
            .order_by(Invitation.email)
        )
    ).all()
    ids = {user_id for _, user_id in picked}
    for review in reviews:
        ids |= {i for i in (review.submitted_by_id, review.decided_by_id) if i is not None}
    found = await people(db, ids)
    return [
        ReviewRead(
            id=review.id,
            submitted_by=found.get(review.submitted_by_id) if review.submitted_by_id else None,
            submitted_at=review.created_at,
            change_note=review.change_note,
            reviewers=sorted(
                (found[user_id] for review_id, user_id in picked if review_id == review.id),
                key=lambda person: person.name,
            ),
            invited=[email for review_id, email in invited if review_id == review.id],
            outcome=review.outcome,
            decided_by=found.get(review.decided_by_id) if review.decided_by_id else None,
            decided_at=review.decided_at,
            comment=review.comment,
        )
        for review in reviews
    ]


async def claim_invited_reviews(
    db: AsyncSession, invitation_id: uuid.UUID, user_id: uuid.UUID
) -> str | None:
    """Make whoever accepted this invitation a reviewer of the reviews it was sent for.

    Returns the version page of the one still open, if any. No commit.
    """
    review_ids = (
        await db.scalars(
            select(SpecReviewInvitee.review_id).where(
                SpecReviewInvitee.invitation_id == invitation_id
            )
        )
    ).all()
    if not review_ids:
        return None
    already = set(
        (
            await db.scalars(
                select(SpecReviewReviewer.review_id).where(
                    SpecReviewReviewer.review_id.in_(review_ids),
                    SpecReviewReviewer.user_id == user_id,
                )
            )
        ).all()
    )
    db.add_all(
        SpecReviewReviewer(review_id=review_id, user_id=user_id)
        for review_id in review_ids
        if review_id not in already
    )
    await db.execute(
        delete(SpecReviewInvitee).where(SpecReviewInvitee.invitation_id == invitation_id)
    )
    open_version = (
        await db.execute(
            select(SpecVersion.spec_id, SpecVersion.number)
            .join(SpecReview, SpecReview.version_id == SpecVersion.id)
            .where(SpecReview.id.in_(review_ids), SpecReview.outcome.is_(None))
        )
    ).first()
    return version_path(open_version[0], open_version[1]) if open_version else None
