import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission, member_permissions
from app.modules.projects.models import Project
from app.modules.projects.schemas import ProjectRef
from app.modules.specs.models import Spec
from app.modules.studies.models import Study, StudyMember, StudyStatusChange
from app.modules.studies.schemas import StudyCreate, StudyRead, StudyStatusUpdate, StudyUpdate
from app.shared.enums import MemberRole
from app.shared.schemas import InnerAccessRead
from app.shared.status import check_status_change


def to_read(
    study: Study,
    project: Project,
    role: MemberRole | None,
    spec_count: int,
    inner: access.InnerAccess | None = None,
) -> StudyRead:
    return StudyRead(
        id=study.id,
        number=study.number,
        title=study.title,
        phase=study.phase,
        description=study.description,
        status=study.status,
        project=ProjectRef(
            id=project.id, code=project.code, title=project.title, status=project.status
        ),
        spec_count=spec_count,
        my_role=role,
        inner_access=InnerAccessRead(role=inner.role, places=inner.places) if inner else None,
        permissions=member_permissions(role, locked=access.lock_of(project, study) is not None),
        created_at=study.created_at,
        updated_at=study.updated_at,
    )


async def _spec_counts(
    db: AsyncSession, user_id: uuid.UUID, roles: dict[uuid.UUID, MemberRole | None]
) -> dict[uuid.UUID, int]:
    """Specifications per study: all where the user has a study role, else the visible ones."""
    if not roles:
        return {}
    base = select(Spec.study_id, func.count()).where(
        Spec.study_id.in_(roles), Spec.deleted_at.is_(None)
    )
    totals = dict((await db.execute(base.group_by(Spec.study_id))).all())
    visible = dict(
        (await db.execute(base.where(access.visible_specs(user_id)).group_by(Spec.study_id))).all()
    )
    return {
        study_id: (totals if role else visible).get(study_id, 0) for study_id, role in roles.items()
    }


async def create_study(
    db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID, data: StudyCreate
) -> StudyRead:
    project, project_access = await access.get_project(db, user_id, project_id)
    project_access.require(Permission.EDIT, "add studies to this project")

    taken = await db.scalar(
        select(Study.id).where(
            Study.project_id == project.id, Study.number == data.number, Study.deleted_at.is_(None)
        )
    )
    if taken is not None:
        raise AppError(409, f"Project {project.code} already has study {data.number}.")

    study = Study(
        project_id=project.id,
        number=data.number,
        title=data.title,
        phase=data.phase,
        description=data.description,
        created_by_id=user_id,
    )
    db.add(study)
    project.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(study)
    # The creator already has a project role (edit or above); no study membership needed
    return to_read(study, project, project_access.role, 0)


async def list_studies(
    db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID
) -> list[StudyRead]:
    project, project_access = await access.get_project(db, user_id, project_id)
    query = select(Study).where(Study.project_id == project.id, Study.deleted_at.is_(None))
    if project_access.role is None:
        query = query.where(access.visible_studies(user_id))
    studies = list((await db.scalars(query.order_by(Study.number))).all())

    roles = await access.study_roles(db, user_id, studies, {project.id: project_access.role})
    counts = await _spec_counts(db, user_id, roles)
    inner = await access.inner_access_in_studies(
        db, user_id, [study_id for study_id, role in roles.items() if role is None]
    )
    return [
        to_read(study, project, roles[study.id], counts.get(study.id, 0), inner.get(study.id))
        for study in studies
    ]


async def read_study(db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID) -> StudyRead:
    study, project, study_access = await access.get_study(db, user_id, study_id)
    counts = await _spec_counts(db, user_id, {study.id: study_access.role})
    inner = (
        await access.inner_access_in_studies(db, user_id, [study.id])
        if study_access.role is None
        else {}
    )
    return to_read(study, project, study_access.role, counts.get(study.id, 0), inner.get(study.id))


async def update_study(
    db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID, data: StudyUpdate
) -> StudyRead:
    study, project, study_access = await access.get_study(db, user_id, study_id)
    study_access.require(Permission.EDIT, "edit this study")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(study, field, value)
    await db.commit()
    await db.refresh(study)
    counts = await _spec_counts(db, user_id, {study.id: study_access.role})
    return to_read(study, project, study_access.role, counts.get(study.id, 0))


async def delete_study(db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID) -> None:
    study, _project, study_access = await access.get_study(db, user_id, study_id)
    study_access.require(Permission.DELETE, "delete this study")
    study.deleted_at = datetime.now(UTC)
    await db.commit()


async def add_member(
    db: AsyncSession,
    study_id: uuid.UUID,
    user_id: uuid.UUID,
    role: MemberRole,
    added_by_id: uuid.UUID,
) -> None:
    """Give someone access to one study (for invitations later, and tests).

    The caller commits.
    """
    db.add(StudyMember(study_id=study_id, user_id=user_id, role=role, added_by_id=added_by_id))


async def set_status(
    db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID, data: StudyStatusUpdate
) -> StudyRead:
    """Its owner completes the study (read-only) or re-opens it; each change is recorded.
    Not while its project is completed."""
    study, project, study_access = await access.get_study(db, user_id, study_id)
    if not study_access.is_owner:
        raise AppError(403, "Only the study's owner can change its status.")
    if project.locked:
        raise AppError(409, "This project is completed: re-open it to make changes.")
    check_status_change(study.status, data.status, "study")
    db.add(
        StudyStatusChange(
            study_id=study.id,
            from_status=study.status,
            to_status=data.status,
            changed_by_id=user_id,
        )
    )
    study.status = data.status
    await db.commit()
    return await read_study(db, user_id, study.id)
