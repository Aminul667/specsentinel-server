"""Versions waiting for someone's review (the dashboard's list).

Apart from schemas.py and service.py because it builds on the specs schemas, which
include review schemas themselves.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import access
from app.modules.auth.permissions import Permission, member_permissions
from app.modules.comments.service import open_thread_count
from app.modules.projects.models import Project
from app.modules.reviews.models import SpecReview, SpecReviewReviewer
from app.modules.reviews.queries import people
from app.modules.reviews.schemas import PersonRead
from app.modules.specs.models import Spec, SpecVersion, spec_identifier, version_label
from app.modules.specs.schemas import SpecSummary
from app.modules.specs.service import to_summary
from app.modules.studies.models import Study
from app.shared.schemas import ApiModel


class WaitingReview(ApiModel):
    """A version waiting for the signed-in user's review."""

    spec: SpecSummary
    version_number: int
    label: str  # SPEC-1001-PPK-v2
    submitted_by: PersonRead | None
    submitted_at: datetime
    change_note: str | None
    open_threads: int  # unresolved comments on its table


async def waiting_for(db: AsyncSession, user_id: uuid.UUID) -> list[WaitingReview]:
    """Open reviews the user was picked for and can still review, oldest submission first."""
    rows = (
        await db.execute(
            select(SpecReview, SpecVersion, Spec, Study, Project)
            .join(SpecReviewReviewer, SpecReviewReviewer.review_id == SpecReview.id)
            .join(SpecVersion, SpecVersion.id == SpecReview.version_id)
            .join(Spec, Spec.id == SpecVersion.spec_id)
            .join(Study, Study.id == Spec.study_id)
            .join(Project, Project.id == Study.project_id)
            .where(
                SpecReviewReviewer.user_id == user_id,
                SpecReview.outcome.is_(None),
                SpecReview.submitted_by_id.is_distinct_from(user_id),
                Spec.deleted_at.is_(None),
                Study.deleted_at.is_(None),
                Project.deleted_at.is_(None),
                access.visible_specs(user_id),
            )
            .order_by(SpecReview.created_at)
        )
    ).all()
    if not rows:
        return []
    projects = {project.id: project for *_, project in rows}
    studies = {study.id: study for *_, study, _ in rows}
    project_roles = await access.project_roles(db, user_id, projects.values())
    study_roles = await access.study_roles(db, user_id, studies.values(), project_roles)
    spec_roles = await access.spec_roles(db, user_id, [row[2] for row in rows], study_roles)
    submitters = await people(db, {r.submitted_by_id for r, *_ in rows if r.submitted_by_id})

    waiting: list[WaitingReview] = []
    for review, version, spec, study, project in rows:
        role = spec_roles[spec.id]
        # Their access may have changed since they were picked
        locked = access.lock_of(project, study) is not None
        if role is None or Permission.REVIEW not in member_permissions(role, locked=locked):
            continue
        identifier = spec_identifier(study.number, spec.dataset_type)
        waiting.append(
            WaitingReview(
                spec=to_summary(spec, study, project, role),
                version_number=version.number,
                label=version_label(identifier, version.number),
                submitted_by=(
                    submitters.get(review.submitted_by_id) if review.submitted_by_id else None
                ),
                submitted_at=review.created_at,
                change_note=review.change_note,
                open_threads=await open_thread_count(db, version.id),
            )
        )
    return waiting
