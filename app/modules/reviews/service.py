import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission, member_permissions
from app.modules.notifications.service import Notifier
from app.modules.reviews.models import SpecReview, SpecReviewReviewer
from app.modules.reviews.queries import people
from app.modules.reviews.schemas import Decision, ReviewDecision, ReviewerCandidate, ReviewSubmit
from app.modules.specs.content import read_content
from app.modules.specs.models import Spec, SpecVersion, spec_identifier, version_label
from app.modules.specs.schemas import SpecVersionRead
from app.modules.specs.service import EDITABLE_STATUSES, STATUS_PHRASES, load_version, read_version
from app.modules.studies.models import Study
from app.modules.users.models import User
from app.shared.enums import MemberRole, ReviewOutcome, SpecVersionStatus


def _version_path(spec_id: uuid.UUID, number: int) -> str:
    return f"/specs/{spec_id}/versions/{number}"


async def _candidates(
    db: AsyncSession, spec: Spec, user_id: uuid.UUID
) -> dict[uuid.UUID, MemberRole]:
    """Who may review this specification (review permission on it), except `user_id`."""
    study = await db.get(Study, spec.study_id)
    if study is None:
        raise AppError(404, "Specification not found.")
    roles = await access.spec_people(db, spec, study)
    return {
        person: role
        for person, role in roles.items()
        if person != user_id and Permission.REVIEW in member_permissions(role)
    }


async def list_reviewers(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID
) -> list[ReviewerCandidate]:
    spec, _study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.EDIT, "submit this specification for review")
    roles = await _candidates(db, spec, user_id)
    found = await people(db, set(roles))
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
    candidates = await _candidates(db, spec, user.id)
    if not picked <= set(candidates):
        raise AppError(
            422,
            "Pick reviewers who can review this specification. You can't review your own.",
        )

    review = SpecReview(
        version_id=version.id, submitted_by_id=user.id, change_note=data.change_note
    )
    db.add(review)
    await db.flush()
    db.add_all(SpecReviewReviewer(review_id=review.id, user_id=user_id) for user_id in picked)
    if data.change_note:
        version.change_note = data.change_note
    _set_status(spec, version, SpecVersionStatus.IN_REVIEW)
    await db.commit()

    for reviewer in (await people(db, picked)).values():
        notifier.review_requested_email(
            to=reviewer.email,
            name=reviewer.name,
            submitter=user.name,
            label=label,
            change_note=data.change_note,
            path=_version_path(spec.id, number),
        )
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
        notifier.review_decided_email(
            to=submitter.email,
            name=submitter.name,
            reviewer=user.name,
            label=version_label(spec_identifier(study.number, spec.dataset_type), number),
            approved=approved,
            comment=data.comment,
            path=_version_path(spec.id, number),
        )
    return await read_version(db, user.id, spec.id, number)
