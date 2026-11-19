import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission, member_permissions
from app.modules.projects.models import Project
from app.modules.projects.schemas import ProjectRef
from app.modules.specs.models import Spec, SpecMember, SpecVersion, spec_identifier, version_label
from app.modules.specs.schemas import (
    SpecCreate,
    SpecRead,
    SpecSummary,
    SpecUpdate,
    SpecVersionSummary,
)
from app.modules.studies.models import Study
from app.modules.studies.schemas import StudyRef
from app.shared.enums import MemberRole, SpecVersionStatus

DATASET_TYPE_NAMES = {"PPK": "PopPK", "PKPD": "PK/PD", "ER": "exposure-response", "OTH": "other"}


def _role(spec_access: access.Access) -> MemberRole:
    """The role on a loaded specification (get_spec already raises 404 without one)."""
    if spec_access.role is None:
        raise AppError(404, "Specification not found.")
    return spec_access.role


def _summary_fields(
    spec: Spec, study: Study, project: Project, role: MemberRole
) -> dict[str, object]:
    identifier = spec_identifier(study.number, spec.dataset_type)
    return {
        "id": spec.id,
        "identifier": identifier,
        "version_label": version_label(identifier, spec.current_version),
        "dataset_type": spec.dataset_type,
        "custom_name": spec.custom_name,
        "current_version": spec.current_version,
        "current_status": spec.current_status,
        "study": StudyRef(id=study.id, number=study.number, title=study.title),
        "project": ProjectRef(id=project.id, code=project.code, title=project.title),
        "my_role": role,
        "permissions": member_permissions(role),
        "created_at": spec.created_at,
        "updated_at": spec.updated_at,
    }


def to_summary(spec: Spec, study: Study, project: Project, role: MemberRole) -> SpecSummary:
    return SpecSummary.model_validate(_summary_fields(spec, study, project, role))


async def _to_read(
    db: AsyncSession, spec: Spec, study: Study, project: Project, role: MemberRole
) -> SpecRead:
    identifier = spec_identifier(study.number, spec.dataset_type)
    versions = (
        await db.scalars(
            select(SpecVersion)
            .where(SpecVersion.spec_id == spec.id)
            .order_by(SpecVersion.number.desc())
        )
    ).all()
    return SpecRead.model_validate(
        {
            **_summary_fields(spec, study, project, role),
            "profile": spec.profile,
            "versions": [
                SpecVersionSummary(
                    number=version.number,
                    label=version_label(identifier, version.number),
                    status=version.status,
                    created_at=version.created_at,
                    updated_at=version.updated_at,
                )
                for version in versions
            ],
        }
    )


async def create_spec(
    db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID, data: SpecCreate
) -> SpecRead:
    study, project, study_access = await access.get_study(db, user_id, study_id)
    study_access.require(Permission.EDIT, "create specifications in this study")

    taken = await db.scalar(
        select(Spec.id).where(
            Spec.study_id == study.id,
            Spec.dataset_type == data.dataset_type,
            Spec.deleted_at.is_(None),
        )
    )
    if taken is not None:
        kind = DATASET_TYPE_NAMES[data.dataset_type.value]
        raise AppError(409, f"Study {study.number} already has a {kind} specification.")

    spec = Spec(
        study_id=study.id,
        dataset_type=data.dataset_type,
        custom_name=data.custom_name,
        current_version=1,
        current_status=SpecVersionStatus.DRAFT,
        created_by_id=user_id,
    )
    db.add(spec)
    await db.flush()
    # Content stays empty until the content format is designed (docs/design, Part B)
    db.add(
        SpecVersion(
            spec_id=spec.id,
            number=1,
            status=SpecVersionStatus.DRAFT,
            content={},
            created_by_id=user_id,
            updated_by_id=user_id,
        )
    )
    now = datetime.now(UTC)
    study.updated_at = now
    project.updated_at = now
    await db.commit()
    await db.refresh(spec)

    return await _to_read(db, spec, study, project, _role(study_access))


async def list_specs(
    db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID
) -> list[SpecSummary]:
    study, project, study_access = await access.get_study(db, user_id, study_id)
    query = select(Spec).where(Spec.study_id == study.id, Spec.deleted_at.is_(None))
    if study_access.role is None:
        query = query.where(access.visible_specs(user_id))
    specs = list((await db.scalars(query.order_by(Spec.dataset_type))).all())
    roles = await access.spec_roles(db, user_id, specs, {study.id: study_access.role})
    return [to_summary(spec, study, project, role) for spec in specs if (role := roles[spec.id])]


async def recent_specs(db: AsyncSession, user_id: uuid.UUID, limit: int) -> list[SpecSummary]:
    rows = (
        await db.execute(
            select(Spec, Study, Project)
            .join(Study, Study.id == Spec.study_id)
            .join(Project, Project.id == Study.project_id)
            .where(
                Spec.deleted_at.is_(None),
                Study.deleted_at.is_(None),
                Project.deleted_at.is_(None),
                access.visible_specs(user_id),
            )
            .order_by(Spec.updated_at.desc())
            .limit(limit)
        )
    ).all()
    if not rows:
        return []
    projects = {project.id: project for _, _, project in rows}
    studies = {study.id: study for _, study, _ in rows}
    project_roles = await access.project_roles(db, user_id, projects.values())
    study_roles = await access.study_roles(db, user_id, studies.values(), project_roles)
    spec_roles = await access.spec_roles(db, user_id, [spec for spec, _, _ in rows], study_roles)
    return [
        to_summary(spec, study, project, role)
        for spec, study, project in rows
        if (role := spec_roles[spec.id])
    ]


async def read_spec(db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID) -> SpecRead:
    spec, study, project, spec_access = await access.get_spec(db, user_id, spec_id)
    return await _to_read(db, spec, study, project, _role(spec_access))


async def update_spec(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, data: SpecUpdate
) -> SpecRead:
    spec, study, project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.EDIT, "rename this specification")
    if "custom_name" in data.model_fields_set:
        spec.custom_name = data.custom_name
    await db.commit()
    await db.refresh(spec)
    return await _to_read(db, spec, study, project, _role(spec_access))


async def delete_spec(db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID) -> None:
    spec, _study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.DELETE, "delete this specification")
    spec.deleted_at = datetime.now(UTC)
    await db.commit()


async def add_member(
    db: AsyncSession,
    spec_id: uuid.UUID,
    user_id: uuid.UUID,
    role: MemberRole,
    added_by_id: uuid.UUID,
) -> None:
    """Give someone access to one specification (for invitations later, and tests).

    The caller commits.
    """
    db.add(SpecMember(spec_id=spec_id, user_id=user_id, role=role, added_by_id=added_by_id))
