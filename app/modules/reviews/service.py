import uuid
from datetime import UTC, datetime
from functools import partial

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission, member_permissions
from app.modules.comments.service import open_thread_count
from app.modules.notifications.inbox import INVITATIONS_PATH, account_for, notify
from app.modules.notifications.service import Notifier
from app.modules.reviews.models import SpecReview, SpecReviewInvitee, SpecReviewReviewer
from app.modules.reviews.queries import people, version_path
from app.modules.reviews.schemas import Decision, ReviewDecision, ReviewerCandidate, ReviewSubmit
from app.modules.sharing.service import grant, issue_invitation
from app.modules.specs.content import read_content
from app.modules.specs.models import Spec, SpecVersion, spec_identifier, version_label
from app.modules.specs.schemas import SpecVersionRead
from app.modules.specs.service import EDITABLE_STATUSES, STATUS_PHRASES, load_version, read_version
from app.modules.users.models import User
from app.modules.users.service import normalize_email
from app.shared.enums import (
    MemberRole,
    NotificationKind,
    ReviewOutcome,
    ShareScope,
    SpecVersionStatus,
)


def _can_review(roles: dict[uuid.UUID, MemberRole], user_id: uuid.UUID) -> set[uuid.UUID]:
    """Of everyone with a role on the specification, who may review it (never `user_id`)."""
    return {
        person
        for person, role in roles.items()
        if person != user_id and Permission.REVIEW in member_permissions(role)
    }


async def list_reviewers(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID
) -> list[ReviewerCandidate]:
    spec, study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.EDIT, "submit this specification for review")
    roles = await access.spec_people(db, spec, study)
    found = await people(db, _can_review(roles, user_id))
    return sorted(
        (
            ReviewerCandidate(**person.model_dump(), role=roles[person.user_id])
            for person in found.values()
        ),
        key=lambda candidate: candidate.name,
    )


async def _open_review(db: AsyncSession, version: SpecVersion) -> SpecReview:
    review = await db.scalar(
        select(SpecReview).where(SpecReview.version_id == version.id, SpecReview.outcome.is_(None))
    )
    if review is None:
        raise AppError(409, "This version isn't in review.")
    return review


def _set_status(spec: Spec, version: SpecVersion, status: SpecVersionStatus) -> None:
    version.status = status
    if version.number == spec.current_version:
        spec.current_status = status


async def submit(
    db: AsyncSession,
    user: User,
    spec_id: uuid.UUID,
    number: int,
    data: ReviewSubmit,
    notifier: Notifier,
) -> SpecVersionRead:
    """Send a draft (or a version with changes requested) to the reviewers picked."""
    spec, study, _project, spec_access = await access.get_spec(db, user.id, spec_id)
    spec_access.require(Permission.EDIT, "submit this specification for review")
    version = await load_version(db, spec.id, number, for_update=True)
    label = version_label(spec_identifier(study.number, spec.dataset_type), number)
    if version.status not in EDITABLE_STATUSES:
        raise AppError(409, f"{label} is {STATUS_PHRASES[version.status]}.")
    content = read_content(version.content)
    if content is None or not (content.sources and content.columns and content.rows):
        raise AppError(
            409, f"Finish setting up {label} first: sources, columns and at least one row."
        )
    picked = set(data.reviewer_ids)
    roles = await access.spec_people(db, spec, study)
    candidates = _can_review(roles, user.id)
    if not picked <= candidates:
        raise AppError(
            422,
            "Pick reviewers who can review this specification. You can't review your own.",
        )
    to_invite: list[str] = []
    for email in dict.fromkeys(normalize_email(address) for address in data.invite_emails):
        if email == normalize_email(user.email):
            raise AppError(422, "You can't review your own work: invite someone else.")
        account = await db.scalar(select(User.id).where(User.email == email))
        if account is None or account not in roles:
            to_invite.append(email)  # no account, or no access yet: invite them
        elif account in candidates:
            picked.add(account)
        elif spec_access.can(Permission.SHARE):
            # They can only view it: make them a reviewer of this specification
            await grant(db, ShareScope.SPEC, spec.id, account, MemberRole.REVIEWER, user.id)
            picked.add(account)
        else:
            raise AppError(
                422,
                f"{email} can only view {spec_identifier(study.number, spec.dataset_type)}. "
                "Ask an owner to make them a reviewer.",
            )

    review = SpecReview(
        version_id=version.id, submitted_by_id=user.id, change_note=data.change_note
    )
    db.add(review)
    await db.flush()
    db.add_all(SpecReviewReviewer(review_id=review.id, user_id=user_id) for user_id in picked)
    invitations: list[tuple[str, str]] = []
    for email in to_invite:
        invitation, token = await issue_invitation(
            db,
            user.id,
            ShareScope.SPEC,
            spec.id,
            email,
            MemberRole.REVIEWER,
            keep_higher_role=True,
        )
        db.add(SpecReviewInvitee(review_id=review.id, invitation_id=invitation.id))
        invitations.append((email, token))
    if data.change_note:
        version.change_note = data.change_note
    _set_status(spec, version, SpecVersionStatus.IN_REVIEW)
    await db.commit()

    path = version_path(spec.id, number)
    for reviewer in (await people(db, picked)).values():
        await notify(
            db,
            user_id=reviewer.user_id,
            kind=NotificationKind.REVIEW_REQUESTED,
            title=f"{user.name} asked you to review {label}",
            body=data.change_note,
            path=path,
            actor_id=user.id,
            send_email=partial(
                notifier.review_requested_email,
                to=reviewer.email,
                name=reviewer.name,
                submitter=user.name,
                label=label,
                change_note=data.change_note,
                path=path,
            ),
        )
    for email, token in invitations:
        send = partial(
            notifier.review_invitation_email,
            to=email,
            submitter=user.name,
            label=label,
            change_note=data.change_note,
            token=token,
        )
        # Someone with an account also sees it in the app (and can accept it there)
        account = await account_for(db, email)
        if account is None:
            send()
            continue
        await notify(
            db,
            user_id=account,
            kind=NotificationKind.INVITATION,
            title=f"{user.name} invited you to review {label}",
            body=data.change_note,
            path=INVITATIONS_PATH,
            actor_id=user.id,
            send_email=send,
        )
    await db.commit()
    return await read_version(db, user.id, spec.id, number)


async def withdraw(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int
) -> SpecVersionRead:
    """Take a version back from review (its submitter or an owner): it's a draft again."""
    spec, _study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    version = await load_version(db, spec.id, number, for_update=True)
    review = await _open_review(db, version)
    if review.submitted_by_id != user_id and not spec_access.can(Permission.DELETE):
        raise AppError(403, "Only whoever submitted it, or an owner, can withdraw it from review.")
    review.outcome = ReviewOutcome.WITHDRAWN
    review.decided_by_id = user_id
    review.decided_at = datetime.now(UTC)
    _set_status(spec, version, SpecVersionStatus.DRAFT)
    await db.commit()
    return await read_version(db, user_id, spec.id, number)


async def decide(
    db: AsyncSession,
    user: User,
    spec_id: uuid.UUID,
    number: int,
    data: ReviewDecision,
    notifier: Notifier,
) -> SpecVersionRead:
    """Approve or request changes: a picked reviewer, never the submitter. First one decides."""
    spec, study, _project, spec_access = await access.get_spec(db, user.id, spec_id)
    spec_access.require(Permission.REVIEW, "review this specification")
    version = await load_version(db, spec.id, number, for_update=True)
    review = await _open_review(db, version)
    picked = await db.scalar(
        select(SpecReviewReviewer.user_id).where(
            SpecReviewReviewer.review_id == review.id, SpecReviewReviewer.user_id == user.id
        )
    )
    if picked is None or review.submitted_by_id == user.id:
        raise AppError(403, "Only the reviewers asked for this review can decide it.")

    approved = data.decision == Decision.APPROVE
    if not approved and not data.comment and await open_thread_count(db, version.id) == 0:
        raise AppError(
            422, "Say what needs to change: in a comment here, or in comments on the table."
        )
    review.outcome = ReviewOutcome.APPROVED if approved else ReviewOutcome.CHANGES_REQUESTED
    review.decided_by_id = user.id
    review.decided_at = datetime.now(UTC)
    review.comment = data.comment
    status = SpecVersionStatus.APPROVED if approved else SpecVersionStatus.CHANGES_REQUESTED
    _set_status(spec, version, status)
    await db.commit()

    submitter = (
        (await people(db, {review.submitted_by_id})).get(review.submitted_by_id)
        if review.submitted_by_id
        else None
    )
    if submitter:
        label = version_label(spec_identifier(study.number, spec.dataset_type), number)
        path = version_path(spec.id, number)
        await notify(
            db,
            user_id=submitter.user_id,
            kind=NotificationKind.REVIEW_DECIDED,
            title=f"{user.name} {'approved' if approved else 'requested changes to'} {label}",
            body=data.comment,
            path=path,
            actor_id=user.id,
            send_email=partial(
                notifier.review_decided_email,
                to=submitter.email,
                name=submitter.name,
                reviewer=user.name,
                label=label,
                approved=approved,
                comment=data.comment,
                path=path,
            ),
        )
        await db.commit()
    return await read_version(db, user.id, spec.id, number)
