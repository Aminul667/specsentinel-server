"""Reading reviews (no access checks: callers have loaded the version through access).

Kept apart from service.py so the specs module can include reviews in a version without
importing the review actions, which build on the specs module.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reviews.models import SpecReview, SpecReviewReviewer
from app.modules.reviews.schemas import PersonRead, ReviewRead
from app.modules.users.models import User


async def people(db: AsyncSession, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, PersonRead]:
    if not user_ids:
        return {}
    users = (await db.scalars(select(User).where(User.id.in_(user_ids)))).all()
    return {
        user.id: PersonRead(user_id=user.id, name=user.name, email=user.email) for user in users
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
            outcome=review.outcome,
            decided_by=found.get(review.decided_by_id) if review.decided_by_id else None,
            decided_at=review.decided_at,
            comment=review.comment,
        )
        for review in reviews
    ]
