"""The dashboard's numbers for the signed-in user (lists come from their own endpoints:
recent specifications, reviews waiting, invitations)."""

import uuid

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.access import service as access
from app.modules.comments.models import SpecComment, SpecCommentMention, SpecCommentThread
from app.modules.dashboard.schemas import DashboardSummary, SpecStatusCounts
from app.modules.programming.models import SpecAssignment
from app.modules.projects.models import Project
from app.modules.reviews.waiting import waiting_for
from app.modules.specs.models import Spec, SpecVersion
from app.modules.studies.models import Study
from app.shared.enums import SpecVersionStatus


def _live_specs(user_id: uuid.UUID) -> list[ColumnElement[bool]]:
    """Specifications you can see, in a live study and project (join Study and Project)."""
    return [
        Spec.deleted_at.is_(None),
        Study.deleted_at.is_(None),
        Project.deleted_at.is_(None),
        access.visible_specs(user_id),
    ]


async def summary(db: AsyncSession, user_id: uuid.UUID) -> DashboardSummary:
    projects = await db.scalar(
        select(func.count())
        .select_from(Project)
        .where(Project.deleted_at.is_(None), access.visible_projects(user_id))
    )
    by_status = dict(
        (
            await db.execute(
                select(Spec.current_status, func.count())
                .join(Study, Study.id == Spec.study_id)
                .join(Project, Project.id == Study.project_id)
                .where(*_live_specs(user_id))
                .group_by(Spec.current_status)
            )
        ).all()
    )
    open_mentions = await db.scalar(
        select(func.count(func.distinct(SpecCommentThread.id)))
        .join(SpecComment, SpecComment.thread_id == SpecCommentThread.id)
        .join(SpecCommentMention, SpecCommentMention.comment_id == SpecComment.id)
        .join(SpecVersion, SpecVersion.id == SpecCommentThread.version_id)
        .join(Spec, Spec.id == SpecVersion.spec_id)
        .join(Study, Study.id == Spec.study_id)
        .join(Project, Project.id == Study.project_id)
        .where(
            SpecCommentMention.user_id == user_id,
            SpecCommentThread.resolved_at.is_(None),
            *_live_specs(user_id),
        )
    )
    programming = await db.scalar(
        select(func.count(func.distinct(SpecAssignment.version_id)))
        .join(SpecVersion, SpecVersion.id == SpecAssignment.version_id)
        .join(Spec, Spec.id == SpecVersion.spec_id)
        .join(Study, Study.id == Spec.study_id)
        .join(Project, Project.id == Study.project_id)
        .where(
            SpecAssignment.user_id == user_id,
            SpecVersion.status == SpecVersionStatus.APPROVED,
            *_live_specs(user_id),
        )
    )
    return DashboardSummary(
        projects=projects or 0,
        specifications=SpecStatusCounts(
            not_started=by_status.get(None, 0),
            draft=by_status.get(SpecVersionStatus.DRAFT, 0),
            in_review=by_status.get(SpecVersionStatus.IN_REVIEW, 0),
            changes_requested=by_status.get(SpecVersionStatus.CHANGES_REQUESTED, 0),
            approved=by_status.get(SpecVersionStatus.APPROVED, 0),
        ),
        reviews_waiting=len(await waiting_for(db, user_id)),
        open_mentions=open_mentions or 0,
        programming=programming or 0,
    )
