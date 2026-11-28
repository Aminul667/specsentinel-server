"""Who can see and do what on projects, studies and specifications.

A user's **effective role** on something is the highest role that applies:

    workspace owner/admin  → owner of every project in the workspace
    project member         → that role on the project, its studies and specifications
    study member           → that role on the study and its specifications
    specification member   → that role on that specification

Someone with access only to things *inside* a project or study can still see that
project/study (name only, to navigate): their `Access.role` there is None.
Anything a user can't see raises 404 (never 403), so it looks like it doesn't exist.

Every query that loads or lists projects, studies or specifications for a user goes
through this module.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import ColumnElement, Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules.auth.permissions import Permission, highest_role, member_permissions
from app.modules.projects.models import Project, ProjectMember
from app.modules.specs.models import Spec, SpecMember, spec_identifier
from app.modules.studies.models import Study, StudyMember
from app.modules.workspaces.models import WorkspaceMember
from app.shared.enums import MemberRole, WorkspaceRole

_WORKSPACE_ADMIN_ROLES = (WorkspaceRole.OWNER, WorkspaceRole.ADMIN)


def lock_of(project: Project, study: Study | None = None) -> str | None:
    """What makes it read-only: its completed project, else its completed study (or None)."""
    if project.locked:
        return "project"
    return "study" if study is not None and study.locked else None


@dataclass(frozen=True)
class Access:
    """The user's effective role on one project/study/specification (None = can only see it).

    `locked_by`: "project" or "study" when that is completed, so only reading (and sharing)
    is allowed.
    """

    role: MemberRole | None
    locked_by: str | None = None

    @property
    def locked(self) -> bool:
        return self.locked_by is not None

    @property
    def permissions(self) -> list[str]:
        return member_permissions(self.role, locked=self.locked)

    @property
    def is_owner(self) -> bool:
        return self.role == MemberRole.OWNER

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions

    def require(self, permission: Permission, action: str) -> None:
        """Raise 403 unless allowed.

        e.g. require(Permission.EDIT, "add studies to this project")
        """
        if self.can(permission):
            return
        if self.locked and permission in member_permissions(self.role):
            raise AppError(409, f"This {self.locked_by} is completed: re-open it to make changes.")
        raise AppError(403, f"You don't have permission to {action}.")


# --- Conditions for queries (lists and visibility) -------------------------------------


def _projects_with_role(user_id: uuid.UUID) -> Select[uuid.UUID]:
    """Projects where the user has a project-level role (member or workspace admin)."""
    return select(Project.id).where(
        or_(
            Project.id.in_(
                select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
            ),
            Project.workspace_id.in_(
                select(WorkspaceMember.workspace_id).where(
                    WorkspaceMember.user_id == user_id,
                    WorkspaceMember.role.in_(_WORKSPACE_ADMIN_ROLES),
                )
            ),
        )
    )


def _studies_with_role(user_id: uuid.UUID) -> Select[uuid.UUID]:
    """Studies where the user has a role through the project or the study itself."""
    return select(Study.id).where(
        or_(
            Study.project_id.in_(_projects_with_role(user_id)),
            Study.id.in_(select(StudyMember.study_id).where(StudyMember.user_id == user_id)),
        )
    )


def _spec_member_ids(user_id: uuid.UUID) -> Select[uuid.UUID]:
    return select(SpecMember.spec_id).where(SpecMember.user_id == user_id)


def visible_specs(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Condition on Spec: the user can see this specification."""
    return or_(
        Spec.study_id.in_(_studies_with_role(user_id)), Spec.id.in_(_spec_member_ids(user_id))
    )


def visible_studies(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Condition on Study: the user has a role there or can see a specification in it."""
    return or_(
        Study.id.in_(_studies_with_role(user_id)),
        Study.id.in_(
            select(Spec.study_id).where(
                Spec.deleted_at.is_(None), Spec.id.in_(_spec_member_ids(user_id))
            )
        ),
    )


def visible_projects(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Condition on Project: the user has a role there or can see a study in it."""
    return or_(
        Project.id.in_(_projects_with_role(user_id)),
        Project.id.in_(
            select(Study.project_id).where(Study.deleted_at.is_(None), visible_studies(user_id))
        ),
    )


# --- Roles in bulk (for lists) -----------------------------------------------------------


async def project_roles(
    db: AsyncSession, user_id: uuid.UUID, projects: Iterable[Project]
) -> dict[uuid.UUID, MemberRole | None]:
    projects = list(projects)
    if not projects:
        return {}
    ids = [project.id for project in projects]
    member_roles = dict(
        (
            await db.execute(
                select(ProjectMember.project_id, ProjectMember.role).where(
                    ProjectMember.user_id == user_id, ProjectMember.project_id.in_(ids)
                )
            )
        ).all()
    )
    admin_workspaces = set(
        (
            await db.scalars(
                select(WorkspaceMember.workspace_id).where(
                    WorkspaceMember.user_id == user_id,
                    WorkspaceMember.role.in_(_WORKSPACE_ADMIN_ROLES),
                    WorkspaceMember.workspace_id.in_({p.workspace_id for p in projects}),
                )
            )
        ).all()
    )
    return {
        project.id: highest_role(
            member_roles.get(project.id),
            MemberRole.OWNER if project.workspace_id in admin_workspaces else None,
        )
        for project in projects
    }


async def study_roles(
    db: AsyncSession,
    user_id: uuid.UUID,
    studies: Iterable[Study],
    project_role_by_id: dict[uuid.UUID, MemberRole | None],
) -> dict[uuid.UUID, MemberRole | None]:
    studies = list(studies)
    if not studies:
        return {}
    member_roles = dict(
        (
            await db.execute(
                select(StudyMember.study_id, StudyMember.role).where(
                    StudyMember.user_id == user_id,
                    StudyMember.study_id.in_([s.id for s in studies]),
                )
            )
        ).all()
    )
    return {
        study.id: highest_role(project_role_by_id.get(study.project_id), member_roles.get(study.id))
        for study in studies
    }


async def spec_roles(
    db: AsyncSession,
    user_id: uuid.UUID,
    specs: Iterable[Spec],
    study_role_by_id: dict[uuid.UUID, MemberRole | None],
) -> dict[uuid.UUID, MemberRole | None]:
    specs = list(specs)
    if not specs:
        return {}
    member_roles = dict(
        (
            await db.execute(
                select(SpecMember.spec_id, SpecMember.role).where(
                    SpecMember.user_id == user_id, SpecMember.spec_id.in_([s.id for s in specs])
                )
            )
        ).all()
    )
    return {
        spec.id: highest_role(study_role_by_id.get(spec.study_id), member_roles.get(spec.id))
        for spec in specs
    }


# --- Loading one item (404 if it isn't visible) ------------------------------------------


async def get_project(
    db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID
) -> tuple[Project, Access]:
    project = await db.scalar(
        select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
    )
    if project is None:
        raise AppError(404, "Project not found.")
    role = (await project_roles(db, user_id, [project]))[project.id]
    if role is None:
        visible = await db.scalar(
            select(Project.id).where(Project.id == project_id, visible_projects(user_id))
        )
        if visible is None:
            raise AppError(404, "Project not found.")
    return project, Access(role, locked_by=lock_of(project))


async def get_study(
    db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID
) -> tuple[Study, Project, Access]:
    row = (
        await db.execute(
            select(Study, Project)
            .join(Project, Project.id == Study.project_id)
            .where(Study.id == study_id, Study.deleted_at.is_(None), Project.deleted_at.is_(None))
        )
    ).first()
    if row is None:
        raise AppError(404, "Study not found.")
    study, project = row
    project_role = (await project_roles(db, user_id, [project]))[project.id]
    role = (await study_roles(db, user_id, [study], {project.id: project_role}))[study.id]
    if role is None:
        visible = await db.scalar(
            select(Study.id).where(Study.id == study_id, visible_studies(user_id))
        )
        if visible is None:
            raise AppError(404, "Study not found.")
    return study, project, Access(role, locked_by=lock_of(project, study))


async def get_spec(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID
) -> tuple[Spec, Study, Project, Access]:
    row = (
        await db.execute(
            select(Spec, Study, Project)
            .join(Study, Study.id == Spec.study_id)
            .join(Project, Project.id == Study.project_id)
            .where(
                Spec.id == spec_id,
                Spec.deleted_at.is_(None),
                Study.deleted_at.is_(None),
                Project.deleted_at.is_(None),
            )
        )
    ).first()
    if row is None:
        raise AppError(404, "Specification not found.")
    spec, study, project = row
    project_role = (await project_roles(db, user_id, [project]))[project.id]
    study_role = (await study_roles(db, user_id, [study], {project.id: project_role}))[study.id]
    role = (await spec_roles(db, user_id, [spec], {study.id: study_role}))[spec.id]
    if role is None:
        raise AppError(404, "Specification not found.")
    return spec, study, project, Access(role, locked_by=lock_of(project, study))


async def spec_people(db: AsyncSession, spec: Spec, study: Study) -> dict[uuid.UUID, MemberRole]:
    """Everyone with a role on this specification, with their effective (highest) role."""
    project = await db.get(Project, study.project_id)
    if project is None:
        return {}
    rows: list[tuple[uuid.UUID, MemberRole]] = []
    for model, column, place_id in (
        (ProjectMember, ProjectMember.project_id, project.id),
        (StudyMember, StudyMember.study_id, study.id),
        (SpecMember, SpecMember.spec_id, spec.id),
    ):
        found = await db.execute(select(model.user_id, model.role).where(column == place_id))
        rows += [(user_id, role) for user_id, role in found.all()]
    admins = await db.scalars(
        select(WorkspaceMember.user_id).where(
            WorkspaceMember.workspace_id == project.workspace_id,
            WorkspaceMember.role.in_(_WORKSPACE_ADMIN_ROLES),
        )
    )
    rows += [(user_id, MemberRole.OWNER) for user_id in admins.all()]
    people: dict[uuid.UUID, MemberRole] = {}
    for user_id, role in rows:
        people[user_id] = highest_role(people.get(user_id), role) or role
    return people


# --- Access only inside (for "your role" where it isn't on the whole project/study) -----


@dataclass(frozen=True)
class InnerAccess:
    """Someone with no role on a project/study, but with access to things inside it."""

    role: MemberRole  # the highest of those roles
    places: list[str]  # where, e.g. ["study 1001", "SPEC-1002-PPK"]


def _merge_inner(rows: Iterable[tuple[uuid.UUID, MemberRole, str]]) -> dict[uuid.UUID, InnerAccess]:
    roles: dict[uuid.UUID, MemberRole] = {}
    places: dict[uuid.UUID, list[str]] = {}
    for owner_id, role, place in rows:
        roles[owner_id] = highest_role(roles.get(owner_id), role) or role
        places.setdefault(owner_id, []).append(place)
    return {owner_id: InnerAccess(roles[owner_id], sorted(places[owner_id])) for owner_id in roles}


async def inner_access_in_projects(
    db: AsyncSession, user_id: uuid.UUID, project_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, InnerAccess]:
    """For each project: the user's studies and specifications inside it (with no project role)."""
    ids = list(project_ids)
    if not ids:
        return {}
    studies = (
        await db.execute(
            select(Study.project_id, StudyMember.role, Study.number)
            .join(StudyMember, StudyMember.study_id == Study.id)
            .where(
                StudyMember.user_id == user_id,
                Study.project_id.in_(ids),
                Study.deleted_at.is_(None),
            )
        )
    ).all()
    specs = (
        await db.execute(
            select(Study.project_id, SpecMember.role, Study.number, Spec.dataset_type)
            .join(Spec, Spec.id == SpecMember.spec_id)
            .join(Study, Study.id == Spec.study_id)
            .where(
                SpecMember.user_id == user_id,
                Study.project_id.in_(ids),
                Spec.deleted_at.is_(None),
                Study.deleted_at.is_(None),
            )
        )
    ).all()
    return _merge_inner(
        [(project_id, role, f"study {number}") for project_id, role, number in studies]
        + [
            (project_id, role, spec_identifier(number, dataset_type))
            for project_id, role, number, dataset_type in specs
        ]
    )


async def inner_access_in_studies(
    db: AsyncSession, user_id: uuid.UUID, study_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, InnerAccess]:
    """For each study: the user's specifications inside it (with no study role)."""
    ids = list(study_ids)
    if not ids:
        return {}
    specs = (
        await db.execute(
            select(Spec.study_id, SpecMember.role, Study.number, Spec.dataset_type)
            .join(Spec, Spec.id == SpecMember.spec_id)
            .join(Study, Study.id == Spec.study_id)
            .where(SpecMember.user_id == user_id, Spec.study_id.in_(ids), Spec.deleted_at.is_(None))
        )
    ).all()
    return _merge_inner(
        (study_id, role, spec_identifier(number, dataset_type))
        for study_id, role, number, dataset_type in specs
    )
