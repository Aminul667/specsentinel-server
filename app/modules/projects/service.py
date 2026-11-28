import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.access.service import Access
from app.modules.auth.permissions import Permission, member_permissions
from app.modules.projects.models import Project, ProjectMember, ProjectStatusChange
from app.modules.projects.schemas import (
    ProjectCreate,
    ProjectRead,
    ProjectStatusUpdate,
    ProjectUpdate,
)
from app.modules.studies.models import Study
from app.modules.users.models import User
from app.modules.workspaces.service import get_personal_workspace
from app.shared.enums import MemberRole, ProjectStatus
from app.shared.pagination import Page, QueryParams
from app.shared.query_builder import paginate
from app.shared.schemas import InnerAccessRead


def to_read(
    project: Project,
    role: MemberRole | None,
    study_count: int,
    inner: access.InnerAccess | None = None,
) -> ProjectRead:
    return ProjectRead(
        id=project.id,
        code=project.code,
        title=project.title,
        compound=project.compound,
        indication=project.indication,
        description=project.description,
        status=project.status,
        study_count=study_count,
        my_role=role,
        inner_access=InnerAccessRead(role=inner.role, places=inner.places) if inner else None,
        permissions=member_permissions(role, locked=project.locked),
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def _study_counts(
    db: AsyncSession, user_id: uuid.UUID, roles: dict[uuid.UUID, MemberRole | None]
) -> dict[uuid.UUID, int]:
    """Studies per project: all of them where the user has a project role, otherwise
    only the ones they can see."""
    if not roles:
        return {}
    base = select(Study.project_id, func.count()).where(
        Study.project_id.in_(roles), Study.deleted_at.is_(None)
    )
    totals = dict((await db.execute(base.group_by(Study.project_id))).all())
    visible = dict(
        (
            await db.execute(base.where(access.visible_studies(user_id)).group_by(Study.project_id))
        ).all()
    )
    return {
        project_id: (totals if role else visible).get(project_id, 0)
        for project_id, role in roles.items()
    }


async def _ensure_code_free(db: AsyncSession, workspace_id: uuid.UUID, code: str) -> None:
    taken = await db.scalar(
        select(Project.id).where(
            Project.workspace_id == workspace_id, Project.code == code, Project.deleted_at.is_(None)
        )
    )
    if taken is not None:
        raise AppError(409, f"You already have a project with the code {code}.")


async def create_project(db: AsyncSession, user: User, data: ProjectCreate) -> ProjectRead:
    workspace = await get_personal_workspace(db, user.id)
    if workspace is None:
        raise AppError(500, "Your workspace is missing.", is_operational=False)
    await _ensure_code_free(db, workspace.id, data.code)

    project = Project(
        workspace_id=workspace.id,
        code=data.code,
        title=data.title,
        compound=data.compound,
        indication=data.indication,
        description=data.description,
        created_by_id=user.id,
    )
    db.add(project)
    await db.flush()
    db.add(
        ProjectMember(
            project_id=project.id, user_id=user.id, role=MemberRole.OWNER, added_by_id=user.id
        )
    )
    await db.commit()
    await db.refresh(project)
    return to_read(project, MemberRole.OWNER, 0)


async def list_projects(
    db: AsyncSession, user_id: uuid.UUID, params: QueryParams, status: ProjectStatus | None = None
) -> Page[ProjectRead]:
    rows, total = await paginate(
        db,
        select(Project).where(Project.deleted_at.is_(None), access.visible_projects(user_id)),
        params,
        searchable=[Project.code, Project.title, Project.compound],
        sortable={
            "updatedAt": Project.updated_at,
            "createdAt": Project.created_at,
            "code": Project.code,
        },
        default_sort=Project.updated_at,
        filters={Project.status: status},
    )
    projects: list[Project] = rows
    roles = await access.project_roles(db, user_id, projects)
    counts = await _study_counts(db, user_id, roles)
    inner = await access.inner_access_in_projects(
        db, user_id, [project_id for project_id, role in roles.items() if role is None]
    )
    items = [
        to_read(project, roles[project.id], counts.get(project.id, 0), inner.get(project.id))
        for project in projects
    ]
    return Page.create(items, total=total, params=params)


async def read_project(
    db: AsyncSession, user_id: uuid.UUID, project: Project, project_access: Access
) -> ProjectRead:
    counts = await _study_counts(db, user_id, {project.id: project_access.role})
    inner = (
        await access.inner_access_in_projects(db, user_id, [project.id])
        if project_access.role is None
        else {}
    )
    return to_read(project, project_access.role, counts.get(project.id, 0), inner.get(project.id))


async def update_project(
    db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID, data: ProjectUpdate
) -> ProjectRead:
    project, project_access = await access.get_project(db, user_id, project_id)
    project_access.require(Permission.EDIT, "edit this project")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    await db.commit()
    await db.refresh(project)
    return await read_project(db, user_id, project, project_access)


async def delete_project(db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID) -> None:
    project, project_access = await access.get_project(db, user_id, project_id)
    project_access.require(Permission.DELETE, "delete this project")
    project.deleted_at = datetime.now(UTC)
    await db.commit()


# Completed and re-opened, back and forth; a re-opened project is never plain Ongoing again
_NEXT_STATUS: dict[ProjectStatus, ProjectStatus] = {
    ProjectStatus.ONGOING: ProjectStatus.COMPLETED,
    ProjectStatus.COMPLETED: ProjectStatus.REOPENED,
    ProjectStatus.REOPENED: ProjectStatus.COMPLETED,
}


async def set_status(
    db: AsyncSession, user: User, project_id: uuid.UUID, data: ProjectStatusUpdate
) -> ProjectRead:
    """The owner completes the project (read-only) or re-opens it; each change is recorded."""
    project, project_access = await access.get_project(db, user.id, project_id)
    if not project_access.is_owner:
        raise AppError(403, "Only the project's owner can change its status.")
    if _NEXT_STATUS[project.status] != data.status:
        raise AppError(409, f"A {project.status.value} project can't become {data.status.value}.")
    db.add(
        ProjectStatusChange(
            project_id=project.id,
            from_status=project.status,
            to_status=data.status,
            changed_by_id=user.id,
        )
    )
    project.status = data.status
    await db.commit()
    await db.refresh(project)
    return await read_project(db, user.id, project, project_access)
