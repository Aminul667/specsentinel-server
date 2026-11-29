import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission, member_permissions
from app.modules.projects.models import Project
from app.modules.projects.schemas import ProjectRef
from app.modules.reviews.queries import version_reviews
from app.modules.specs.compare import VersionComparison, compare
from app.modules.specs.content import (
    CONTENT_SCHEMA_VERSION,
    MAX_ROWS,
    ColumnType,
    OutputDataset,
    SpecColumn,
    SpecContent,
    SpecRow,
    read_content,
)
from app.modules.specs.models import Spec, SpecMember, SpecVersion, version_label
from app.modules.specs.rich_text import normalize_rich_text, plain_to_rich, rich_to_plain
from app.modules.specs.schemas import (
    ColumnsUpdate,
    OutputUpdate,
    RowCreate,
    RowMove,
    RowSaved,
    RowsUpdate,
    RowValuesUpdate,
    SourcesUpdate,
    SpecCreate,
    SpecRead,
    SpecSummary,
    SpecUpdate,
    SpecVersionRead,
    SpecVersionSummary,
    TextsUpdate,
)
from app.modules.studies.models import Study
from app.modules.studies.schemas import StudyRef
from app.modules.users.models import User
from app.shared.enums import MemberRole, SpecVersionStatus

# Versions whose basics (and later content) can still be changed
EDITABLE_STATUSES = {SpecVersionStatus.DRAFT, SpecVersionStatus.CHANGES_REQUESTED}
STATUS_PHRASES = {
    SpecVersionStatus.DRAFT: "still a draft",
    SpecVersionStatus.IN_REVIEW: "in review",
    SpecVersionStatus.CHANGES_REQUESTED: "waiting for the requested changes",
    SpecVersionStatus.APPROVED: "approved",
}


def _role(spec_access: access.Access) -> MemberRole:
    """The role on a loaded specification (get_spec already raises 404 without one)."""
    if spec_access.role is None:
        raise AppError(404, "Specification not found.")
    return spec_access.role


def _summary_fields(
    spec: Spec, study: Study, project: Project, role: MemberRole
) -> dict[str, object]:
    identifier = spec.name
    return {
        "id": spec.id,
        "identifier": identifier,
        "version_label": version_label(identifier, spec.current_version or spec.start_version),
        "start_version": spec.start_version,
        "current_version": spec.current_version,
        "current_status": spec.current_status,
        "study": StudyRef(id=study.id, number=study.number, title=study.title, status=study.status),
        "project": ProjectRef(
            id=project.id, code=project.code, title=project.title, status=project.status
        ),
        "my_role": role,
        "permissions": member_permissions(role, locked=access.lock_of(project, study) is not None),
        "created_at": spec.created_at,
        "updated_at": spec.updated_at,
    }


def to_summary(spec: Spec, study: Study, project: Project, role: MemberRole) -> SpecSummary:
    return SpecSummary.model_validate(_summary_fields(spec, study, project, role))


def _version_fields(
    version: SpecVersion, identifier: str, creator: str | None
) -> dict[str, object]:
    content = read_content(version.content)
    output = content.output if content else None
    return {
        "number": version.number,
        "label": version_label(identifier, version.number),
        "status": version.status,
        "dataset_name": output.dataset_name if output else None,
        "dataset_format": output.dataset_format if output else None,
        "source_count": len(content.sources) if content else 0,
        "column_count": len(content.columns) if content else 0,
        "row_count": len(content.rows) if content else 0,
        "created_by": creator,
        "change_note": version.change_note,
        "created_at": version.created_at,
        "updated_at": version.updated_at,
    }


def _new_version_blocked(spec: Spec, identifier: str) -> str | None:
    """Why a new version can't start: the latest must be approved first (None if it can)."""
    if spec.current_version is None or spec.current_status is None:
        return None
    if spec.current_status == SpecVersionStatus.APPROVED:
        return None
    label = version_label(identifier, spec.current_version)
    phrase = STATUS_PHRASES[spec.current_status]
    return f"{label} is {phrase}. A new version can start once it's approved."


async def _to_read(
    db: AsyncSession, spec: Spec, study: Study, project: Project, role: MemberRole
) -> SpecRead:
    identifier = spec.name
    rows = (
        await db.execute(
            select(SpecVersion, User.name)
            .outerjoin(User, User.id == SpecVersion.created_by_id)
            .where(SpecVersion.spec_id == spec.id)
            .order_by(SpecVersion.number.desc())
        )
    ).all()
    return SpecRead.model_validate(
        {
            **_summary_fields(spec, study, project, role),
            "profile": spec.profile,
            "versions": [
                SpecVersionSummary.model_validate(_version_fields(version, identifier, creator))
                for version, creator in rows
            ],
            "new_version_blocked": _new_version_blocked(spec, identifier),
        }
    )


async def _check_labels_free(
    db: AsyncSession,
    study: Study,
    name: str,
    numbers: Iterable[int],
    *,
    but: uuid.UUID | None,
) -> None:
    """409 if another specification in the study already uses one of these version names
    (<name>-v<number>; a specification uses its first version's number up to its latest).
    Names compare without case: spec-1001 and SPEC-1001 are the same."""
    query = select(Spec).where(
        Spec.study_id == study.id,
        func.lower(Spec.name) == name.lower(),
        Spec.deleted_at.is_(None),
    )
    if but is not None:
        query = query.where(Spec.id != but)
    wanted = set(numbers)
    for other in (await db.scalars(query)).all():
        used = range(other.start_version, (other.current_version or other.start_version) + 1)
        if clash := sorted(wanted & set(used)):
            raise AppError(
                409,
                f"Study {study.number} already has {version_label(other.name, clash[0])}. "
                "Pick another name or version number.",
            )


async def create_spec(
    db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID, data: SpecCreate
) -> SpecRead:
    """Create the specification only (its name and first version's number); that version
    comes from `create_version`."""
    study, project, study_access = await access.get_study(db, user_id, study_id)
    study_access.require(Permission.EDIT, "create specifications in this study")
    await _check_labels_free(db, study, data.name, [data.start_version], but=None)

    spec = Spec(
        study_id=study.id,
        name=data.name,
        start_version=data.start_version,
        created_by_id=user_id,
    )
    db.add(spec)
    now = datetime.now(UTC)
    study.updated_at = now
    project.updated_at = now
    await db.commit()
    await db.refresh(spec)

    return await _to_read(db, spec, study, project, _role(study_access))


async def list_specs(db: AsyncSession, user_id: uuid.UUID, study_id: uuid.UUID) -> list[SpecRead]:
    """The study's specifications you can see, each with its versions."""
    study, project, study_access = await access.get_study(db, user_id, study_id)
    query = select(Spec).where(Spec.study_id == study.id, Spec.deleted_at.is_(None))
    if study_access.role is None:
        query = query.where(access.visible_specs(user_id))
    specs = list((await db.scalars(query.order_by(Spec.name, Spec.start_version))).all())
    roles = await access.spec_roles(db, user_id, specs, {study.id: study_access.role})
    return [
        await _to_read(db, spec, study, project, role) for spec in specs if (role := roles[spec.id])
    ]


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
    if data.name is not None and data.name != spec.name:
        numbers = range(spec.start_version, (spec.current_version or spec.start_version) + 1)
        await _check_labels_free(db, study, data.name, numbers, but=spec.id)
        spec.name = data.name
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


# --- Versions ------------------------------------------------------------------------


async def _version_read(
    db: AsyncSession,
    version: SpecVersion,
    spec: Spec,
    study: Study,
    project: Project,
    role: MemberRole,
) -> SpecVersionRead:
    identifier = spec.name
    creator = (
        await db.scalar(select(User.name).where(User.id == version.created_by_id))
        if version.created_by_id
        else None
    )
    content = read_content(version.content)
    permissions = member_permissions(role, locked=access.lock_of(project, study) is not None)
    if version.status not in EDITABLE_STATUSES:
        permissions = [p for p in permissions if p != Permission.EDIT]
    if version.status == SpecVersionStatus.APPROVED:
        permissions = [p for p in permissions if p != Permission.COMMENT]
    return SpecVersionRead.model_validate(
        {
            **_version_fields(version, identifier, creator),
            "revision": version.revision,
            "output": content.output if content else None,
            "sources": content.sources if content else [],
            "columns": content.columns if content else [],
            "rows": content.rows if content else [],
            "text_before": content.text_before if content else "",
            "text_after": content.text_after if content else "",
            "columns_revision": content.columns_revision if content else 0,
            "spec": to_summary(spec, study, project, role),
            "permissions": permissions,
            "reviews": await version_reviews(db, version.id),
        }
    )


async def create_version(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, output: OutputDataset
) -> SpecVersionRead:
    """Create v1 as a draft from its output dataset (step 1 of the setup)."""
    spec, study, project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.EDIT, "create versions of this specification")
    if spec.current_version is not None:
        identifier = spec.name
        raise AppError(
            409,
            f"{identifier} already has versions. Later versions start as a copy of the "
            "latest approved one.",
        )
    content = SpecContent(output=output, sources=[], columns=[], rows=[])
    return await _add_version(db, user_id, (spec, study, project, spec_access), content)


async def start_next_version(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID
) -> SpecVersionRead:
    """Start the next version as a draft copy of the latest one, once that is approved."""
    spec, study, project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.EDIT, "create versions of this specification")
    identifier = spec.name
    if spec.current_version is None:
        raise AppError(409, f"{identifier} has no version yet. Create v1 first.")
    if blocked := _new_version_blocked(spec, identifier):
        raise AppError(409, blocked)
    latest = await load_version(db, spec.id, spec.current_version)
    content = read_content(latest.content)
    if content is None:
        raise AppError(409, f"{version_label(identifier, latest.number)} has no content to copy.")
    return await _add_version(db, user_id, (spec, study, project, spec_access), content)


async def _add_version(
    db: AsyncSession,
    user_id: uuid.UUID,
    loaded: tuple[Spec, Study, Project, access.Access],
    content: SpecContent,
) -> SpecVersionRead:
    """Add the specification's next version as a draft with this content."""
    spec, study, project, spec_access = loaded
    number = spec.current_version + 1 if spec.current_version else spec.start_version
    await _check_labels_free(db, study, spec.name, [number], but=spec.id)
    version = SpecVersion(
        spec_id=spec.id,
        number=number,
        status=SpecVersionStatus.DRAFT,
        content=content.model_dump(mode="json"),
        schema_version=CONTENT_SCHEMA_VERSION,
        created_by_id=user_id,
        updated_by_id=user_id,
    )
    db.add(version)
    spec.current_version = number
    spec.current_status = SpecVersionStatus.DRAFT
    now = datetime.now(UTC)
    study.updated_at = now
    project.updated_at = now
    await db.commit()
    await db.refresh(version)
    await db.refresh(spec)
    return await _version_read(db, version, spec, study, project, _role(spec_access))


async def delete_version(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int
) -> None:
    """Delete the latest version while it isn't approved or in review (owners only).

    The version before it becomes the current one again; without one, the specification
    goes back to having no version.
    """
    spec, study, project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.DELETE, "delete versions of this specification")
    version = await load_version(db, spec.id, number, for_update=True)
    label = version_label(spec.name, number)
    if number != spec.current_version:
        raise AppError(409, f"{label} isn't the latest version. Only the latest can be deleted.")
    if version.status not in EDITABLE_STATUSES:
        raise AppError(409, f"{label} is {STATUS_PHRASES[version.status]} and can't be deleted.")
    previous = await load_version(db, spec.id, number - 1) if number > spec.start_version else None
    await db.delete(version)
    spec.current_version = previous.number if previous else None
    spec.current_status = previous.status if previous else None
    now = datetime.now(UTC)
    study.updated_at = now
    project.updated_at = now
    await db.commit()


async def load_version(
    db: AsyncSession, spec_id: uuid.UUID, number: int, *, for_update: bool = False
) -> SpecVersion:
    query = select(SpecVersion).where(SpecVersion.spec_id == spec_id, SpecVersion.number == number)
    if for_update:
        # Saves change the JSON content as a whole: one at a time per version
        query = query.with_for_update()
    version = await db.scalar(query)
    if version is None:
        raise AppError(404, "Version not found.")
    return version


async def read_version(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int
) -> SpecVersionRead:
    spec, study, project, spec_access = await access.get_spec(db, user_id, spec_id)
    version = await load_version(db, spec.id, number)
    return await _version_read(db, version, spec, study, project, _role(spec_access))


@dataclass
class _Saved:
    """A version just saved, with what building a response needs."""

    version: SpecVersion
    content: SpecContent
    spec: Spec
    study: Study
    project: Project
    role: MemberRole


async def _save_section(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    revision: int | None,
    change: Callable[[SpecContent], None],
) -> SpecVersionRead:
    """Change part of a draft version's content and return the whole version (see _save)."""
    saved = await _save(db, user_id, spec_id, number, revision, change)
    return await _version_read(
        db, saved.version, saved.spec, saved.study, saved.project, saved.role
    )


async def _save(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    revision: int | None,
    change: Callable[[SpecContent], None],
) -> _Saved:
    """Change part of a draft version's content, validated as a whole before it's saved.

    With a `revision`, refused if someone saved the version since (sections edited as a
    whole: output, sources, columns). Row and cell changes pass None: they touch only
    their row, so people editing different rows don't block each other.
    """
    spec, study, project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.EDIT, "edit this specification")
    version = await load_version(db, spec.id, number, for_update=True)
    label = version_label(spec.name, number)
    if version.status not in EDITABLE_STATUSES:
        raise AppError(409, f"{label} is {STATUS_PHRASES[version.status]} and can't change.")
    if revision is not None and version.revision != revision:
        raise AppError(
            409, f"Someone else saved {label} after you opened it. Reload to see their changes."
        )
    content = read_content(version.content)
    if content is None:
        raise AppError(409, f"{label} has no output dataset yet.")

    change(content)
    try:
        # Rules across sections (e.g. row values only for existing columns) are checked here
        content = SpecContent.model_validate(content.model_dump(mode="json"))
    except ValidationError as error:
        raise AppError(422, str(error.errors()[0]["msg"]).removeprefix("Value error, ")) from error
    version.content = content.model_dump(mode="json")
    version.schema_version = CONTENT_SCHEMA_VERSION
    version.revision += 1
    version.updated_by_id = user_id
    spec.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(version)
    await db.refresh(spec)
    return _Saved(version, content, spec, study, project, _role(spec_access))


async def update_output(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, data: OutputUpdate
) -> SpecVersionRead:
    """Step 1 again: replace a draft's output dataset."""

    def change(content: SpecContent) -> None:
        content.output = data.output

    return await _save_section(db, user_id, spec_id, number, data.revision, change)


async def update_sources(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, data: SourcesUpdate
) -> SpecVersionRead:
    """Step 2: replace a draft's source datasets (at least one)."""

    def change(content: SpecContent) -> None:
        content.sources = data.sources

    return await _save_section(db, user_id, spec_id, number, data.revision, change)


async def update_columns(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, data: ColumnsUpdate
) -> SpecVersionRead:
    """Step 3: replace a draft's specification table columns (new ones get an id).

    Columns that were locked and still are must keep their place (locked columns are
    always the first ones), and can't be deleted while locked. Refused if someone else
    changed the columns since `data.columns_revision`.
    """

    def change(content: SpecContent) -> None:
        if content.columns_revision != data.columns_revision:
            raise AppError(
                409,
                "Someone else changed the columns after you opened them. "
                "Reload to see their changes.",
            )
        content.columns_revision += 1
        new_positions = {column.id: index for index, column in enumerate(data.columns) if column.id}
        locked_now = {column.id for column in data.columns if column.id and column.locked}
        old = content.columns
        old_types = {column.id: column.type for column in old}
        for index, column in enumerate(old):
            if not column.locked:
                continue
            if column.id not in new_positions:
                raise AppError(422, f"Unlock the column {column.name} before deleting it.")
            if column.id in locked_now and new_positions[column.id] != index:
                raise AppError(422, f"The column {column.name} is locked in its place.")
        content.columns = [
            SpecColumn(
                id=column.id or uuid.uuid4().hex[:12],
                name=column.name,
                type=column.type,
                options=column.options,
                locked=column.locked,
                width=column.width,
            )
            for column in data.columns
        ]
        # A deleted column takes its values with it
        kept = {column.id for column in content.columns}
        for row in content.rows:
            row.values = {key: value for key, value in row.values.items() if key in kept}
        # A changed type keeps the content: plain text becomes paragraphs, rich text its text
        for column in content.columns:
            before = old_types.get(column.id)
            if before is None or before == column.type:
                continue
            for row in content.rows:
                if column.id in row.values:
                    row.values[column.id] = _convert(row.values[column.id], before, column.type)
                    if not row.values[column.id]:
                        del row.values[column.id]

    return await _save_section(db, user_id, spec_id, number, None, change)


def _convert(value: str, before: ColumnType, after: ColumnType) -> str:
    """A cell's value when its column changes type (text and status are both plain text)."""
    if after == ColumnType.RICH_TEXT:
        return plain_to_rich(value)
    if before == ColumnType.RICH_TEXT:
        return rich_to_plain(value)
    return value


# --- Rows (variables) ----------------------------------------------------------------------


def _row_index(content: SpecContent, row_id: str) -> int:
    for index, row in enumerate(content.rows):
        if row.id == row_id:
            return index
    raise AppError(404, "Row not found. Someone may have deleted it; reload to see.")


async def add_row(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, data: RowCreate
) -> SpecVersionRead:
    """Insert a row (at `position`, or at the end): empty, a copy of another row, and/or
    with the given values (e.g. putting back a deleted row)."""

    def change(content: SpecContent) -> None:
        if not content.columns:
            raise AppError(409, "Add the specification table's columns before its rows.")
        if len(content.rows) >= MAX_ROWS:
            raise AppError(422, f"A specification table can have up to {MAX_ROWS} rows.")
        values: dict[str, str] = {}
        if data.copy_from:
            values = dict(content.rows[_row_index(content, data.copy_from)].values)
        values = _merge_values(content, values, data.values)
        position = len(content.rows) if data.position is None else data.position
        row = SpecRow(id=uuid.uuid4().hex[:12], values=values)
        content.rows.insert(min(position, len(content.rows)), row)

    return await _save_section(db, user_id, spec_id, number, None, change)


async def update_row(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    row_id: str,
    data: RowValuesUpdate,
) -> RowSaved:
    """Set some cells of a row (by column id); "" empties a cell. Other cells are kept.

    Returns just that row and the version's new revision: cell saves are the most frequent,
    so they don't send the whole table back.
    """

    def change(content: SpecContent) -> None:
        row = content.rows[_row_index(content, row_id)]
        row.values = _merge_values(content, row.values, data.values)

    saved = await _save(db, user_id, spec_id, number, None, change)
    row = saved.content.rows[_row_index(saved.content, row_id)]
    return RowSaved(row=row, revision=saved.version.revision, updated_at=saved.version.updated_at)


def _merge_values(
    content: SpecContent, current: dict[str, str], changes: dict[str, str]
) -> dict[str, str]:
    """A row's values with `changes` applied: "" empties a cell; rich text is cleaned."""
    rich = {column.id for column in content.columns if column.type == ColumnType.RICH_TEXT}
    values = dict(current)
    for column_id, value in changes.items():
        if column_id in rich:
            try:
                value = normalize_rich_text(value)
            except ValueError as error:
                raise AppError(422, str(error)) from error
        if value == "":
            values.pop(column_id, None)
        else:
            values[column_id] = value
    return values


async def update_rows(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, data: RowsUpdate
) -> SpecVersionRead:
    """Set cells in many rows and add new rows at the end, all in one save (e.g. a paste)."""

    def change(content: SpecContent) -> None:
        if len(content.rows) + len(data.new_rows) > MAX_ROWS:
            raise AppError(422, f"A specification table can have up to {MAX_ROWS} rows.")
        for update in data.updates:
            row = content.rows[_row_index(content, update.row_id)]
            row.values = _merge_values(content, row.values, update.values)
        for values in data.new_rows:
            new_values = _merge_values(content, {}, values)
            content.rows.append(SpecRow(id=uuid.uuid4().hex[:12], values=new_values))

    return await _save_section(db, user_id, spec_id, number, None, change)


async def move_row(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    row_id: str,
    data: RowMove,
) -> SpecVersionRead:
    def change(content: SpecContent) -> None:
        row = content.rows.pop(_row_index(content, row_id))
        content.rows.insert(min(data.position, len(content.rows)), row)

    return await _save_section(db, user_id, spec_id, number, None, change)


async def delete_row(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, row_id: str
) -> SpecVersionRead:
    def change(content: SpecContent) -> None:
        content.rows.pop(_row_index(content, row_id))

    return await _save_section(db, user_id, spec_id, number, None, change)


async def update_texts(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    data: TextsUpdate,
) -> SpecVersionRead:
    """Set the rich text before and/or after the table (like cells: no revision check)."""

    def change(content: SpecContent) -> None:
        try:
            if data.text_before is not None:
                content.text_before = normalize_rich_text(data.text_before)
            if data.text_after is not None:
                content.text_after = normalize_rich_text(data.text_after)
        except ValueError as error:
            raise AppError(422, str(error)) from error

    return await _save_section(db, user_id, spec_id, number, None, change)


async def compare_versions(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, base: int
) -> VersionComparison:
    """What changed from version `base` to version `number` (either may be the older one)."""
    spec, _study, _project, _access = await access.get_spec(db, user_id, spec_id)
    if base == number:
        raise AppError(422, "Pick another version to compare with.")
    identifier = spec.name
    contents: list[SpecContent] = []
    for version_number in (base, number):
        content = read_content((await load_version(db, spec.id, version_number)).content)
        if content is None:
            raise AppError(409, f"{version_label(identifier, version_number)} isn't set up yet.")
        contents.append(content)
    return compare(
        contents[0],
        contents[1],
        base_number=base,
        base_label=version_label(identifier, base),
        number=number,
        label=version_label(identifier, number),
    )
