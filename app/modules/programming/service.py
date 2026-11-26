import uuid
from collections import Counter
from dataclasses import dataclass
from functools import partial

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission
from app.modules.notifications.inbox import notify
from app.modules.notifications.service import Notifier
from app.modules.programming.models import RowMark, SpecAssignment, WorkspaceStart
from app.modules.programming.schemas import (
    AssignmentRead,
    AssignmentsUpdate,
    MarksUpdate,
    MyWorkspaceRead,
    RowMarkRead,
    StatusCounts,
)
from app.modules.reviews.queries import people, version_path
from app.modules.specs.content import SpecContent, read_content
from app.modules.specs.models import Spec, SpecVersion, spec_identifier, version_label
from app.modules.specs.service import load_version
from app.modules.studies.models import Study
from app.modules.users.models import User
from app.shared.enums import AssignmentRole, NotificationKind, RowStatus, SpecVersionStatus

ROLE_NAMES = {
    AssignmentRole.MAIN_PROGRAMMER: "main programmer",
    AssignmentRole.QC_PROGRAMMER: "QC programmer",
}


@dataclass
class _Approved:
    spec: Spec
    study: Study
    version: SpecVersion
    content: SpecContent
    access: access.Access

    @property
    def label(self) -> str:
        return version_label(
            spec_identifier(self.study.number, self.spec.dataset_type), self.version.number
        )


async def _approved(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int
) -> _Approved:
    """An approved version the user can see (404 if they can't; 409 if it isn't approved)."""
    spec, study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    version = await load_version(db, spec.id, number)
    content = read_content(version.content)
    if version.status != SpecVersionStatus.APPROVED or content is None:
        raise AppError(409, "Only approved versions have workspaces and programmers.")
    return _Approved(spec, study, version, content, spec_access)


def _counts(content: SpecContent, statuses: dict[str, RowStatus]) -> StatusCounts:
    tally = Counter(statuses.get(row.id, RowStatus.TODO) for row in content.rows)
    return StatusCounts(
        todo=tally[RowStatus.TODO],
        in_progress=tally[RowStatus.IN_PROGRESS],
        done=tally[RowStatus.DONE],
        blocked=tally[RowStatus.BLOCKED],
        total=len(content.rows),
    )


# --- Your workspace ----------------------------------------------------------------------


async def _carry_over(db: AsyncSession, approved: _Approved, user_id: uuid.UUID) -> None:
    """The first time someone opens a version's workspace: copy their marks from the latest
    earlier approved version they marked. Rows that changed go back to To do (keeping their
    colour and note); rows that were removed are left behind."""
    if await db.get(WorkspaceStart, (approved.version.id, user_id)):
        return
    earlier = (
        await db.execute(
            select(SpecVersion)
            .join(RowMark, RowMark.version_id == SpecVersion.id)
            .where(
                SpecVersion.spec_id == approved.spec.id,
                SpecVersion.number < approved.version.number,
                SpecVersion.status == SpecVersionStatus.APPROVED,
                RowMark.user_id == user_id,
            )
            .order_by(SpecVersion.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    copied_from = None
    old_content = read_content(earlier.content) if earlier else None
    if earlier and old_content:
        copied_from = earlier.number
        old_values = {row.id: row.values for row in old_content.rows}
        new_values = {row.id: row.values for row in approved.content.rows}
        marks = (
            await db.scalars(
                select(RowMark).where(RowMark.version_id == earlier.id, RowMark.user_id == user_id)
            )
        ).all()
        for mark in marks:
            if mark.row_id not in new_values:
                continue  # removed in this version
            changed = new_values[mark.row_id] != old_values.get(mark.row_id)
            db.add(
                RowMark(
                    version_id=approved.version.id,
                    user_id=user_id,
                    row_id=mark.row_id,
                    status=RowStatus.TODO if changed else mark.status,
                    color=mark.color,
                    note=mark.note,
                )
            )
    db.add(WorkspaceStart(version_id=approved.version.id, user_id=user_id, copied_from=copied_from))
    await db.commit()


async def _workspace_read(
    db: AsyncSession, approved: _Approved, user_id: uuid.UUID
) -> MyWorkspaceRead:
    marks = (
        await db.scalars(
            select(RowMark).where(
                RowMark.version_id == approved.version.id, RowMark.user_id == user_id
            )
        )
    ).all()
    start = await db.get(WorkspaceStart, (approved.version.id, user_id))
    return MyWorkspaceRead(
        marks=[
            RowMarkRead(
                row_id=mark.row_id,
                status=mark.status,
                color=mark.color,
                note=mark.note,
                updated_at=mark.updated_at,
            )
            for mark in marks
        ],
        counts=_counts(approved.content, {mark.row_id: mark.status for mark in marks}),
        copied_from=start.copied_from if start else None,
    )


async def my_workspace(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int
) -> MyWorkspaceRead:
    """Your own marks on an approved version (carried over from the last one the first time)."""
    approved = await _approved(db, user_id, spec_id, number)
    await _carry_over(db, approved, user_id)
    return await _workspace_read(db, approved, user_id)


async def update_marks(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, data: MarksUpdate
) -> MyWorkspaceRead:
    approved = await _approved(db, user_id, spec_id, number)
    await _carry_over(db, approved, user_id)
    known = {row.id for row in approved.content.rows}
    if not set(data.row_ids) <= known:
        raise AppError(422, "Some of those rows aren't in this version.")
    existing = {
        mark.row_id: mark
        for mark in (
            await db.scalars(
                select(RowMark).where(
                    RowMark.version_id == approved.version.id,
                    RowMark.user_id == user_id,
                    RowMark.row_id.in_(data.row_ids),
                )
            )
        ).all()
    }
    for row_id in dict.fromkeys(data.row_ids):
        mark = existing.get(row_id)
        if mark is None:
            mark = RowMark(
                version_id=approved.version.id,
                user_id=user_id,
                row_id=row_id,
                status=RowStatus.TODO,
            )
            db.add(mark)
        if "status" in data.model_fields_set:
            mark.status = data.status or RowStatus.TODO
        if "color" in data.model_fields_set:
            mark.color = data.color
        if "note" in data.model_fields_set:
            mark.note = data.note
    await db.flush()
    # A mark back to To do with no colour and no note is the same as none
    await db.execute(
        delete(RowMark).where(
            RowMark.version_id == approved.version.id,
            RowMark.user_id == user_id,
            RowMark.status == RowStatus.TODO,
            RowMark.color.is_(None),
            RowMark.note.is_(None),
        )
    )
    await db.commit()
    return await _workspace_read(db, approved, user_id)


# --- Assignments -------------------------------------------------------------------------


async def _assignments_read(
    db: AsyncSession, approved: _Approved, with_counts: bool
) -> list[AssignmentRead]:
    rows = (
        await db.scalars(
            select(SpecAssignment)
            .where(SpecAssignment.version_id == approved.version.id)
            .order_by(SpecAssignment.created_at)
        )
    ).all()
    found = await people(db, {row.user_id for row in rows})
    statuses: dict[uuid.UUID, dict[str, RowStatus]] = {}
    if with_counts and rows:
        marks = (
            await db.execute(
                select(RowMark.user_id, RowMark.row_id, RowMark.status).where(
                    RowMark.version_id == approved.version.id,
                    RowMark.user_id.in_({row.user_id for row in rows}),
                )
            )
        ).all()
        for user_id, row_id, status in marks:
            statuses.setdefault(user_id, {})[row_id] = status
    return [
        AssignmentRead(
            person=found[row.user_id],
            role=row.role,
            assigned_at=row.created_at,
            counts=_counts(approved.content, statuses.get(row.user_id, {}))
            if with_counts
            else None,
        )
        for row in rows
        if row.user_id in found
    ]


async def list_assignments(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int
) -> list[AssignmentRead]:
    """Who's assigned (anyone who can see it); owners also see each one's progress counts."""
    approved = await _approved(db, user_id, spec_id, number)
    return await _assignments_read(db, approved, approved.access.can(Permission.SHARE))


async def set_assignments(
    db: AsyncSession,
    user: User,
    spec_id: uuid.UUID,
    number: int,
    data: AssignmentsUpdate,
    notifier: Notifier,
) -> list[AssignmentRead]:
    """Owners pick the main and QC programmers among people who already have access; the
    newly assigned are notified. Nobody's access changes."""
    approved = await _approved(db, user.id, spec_id, number)
    approved.access.require(Permission.SHARE, "assign programmers to this version")
    wanted = {(uid, AssignmentRole.MAIN_PROGRAMMER) for uid in data.main_programmer_ids} | {
        (uid, AssignmentRole.QC_PROGRAMMER) for uid in data.qc_programmer_ids
    }
    with_access = set(await access.spec_people(db, approved.spec, approved.study))
    if not {uid for uid, _ in wanted} <= with_access:
        raise AppError(
            422,
            "Only people who have access to this specification can be assigned. "
            "Share it with them first.",
        )
    current = {
        (row.user_id, row.role): row
        for row in (
            await db.scalars(
                select(SpecAssignment).where(SpecAssignment.version_id == approved.version.id)
            )
        ).all()
    }
    for key, row in current.items():
        if key not in wanted:
            await db.delete(row)
    added = [key for key in wanted if key not in current]
    for user_id, role in added:
        db.add(
            SpecAssignment(
                version_id=approved.version.id, user_id=user_id, role=role, assigned_by_id=user.id
            )
        )
    await db.flush()

    path = f"{version_path(approved.spec.id, approved.version.number)}/workspace"
    found = await people(db, {user_id for user_id, _ in added})
    for user_id, role in added:
        person = found.get(user_id)
        if person is None or user_id == user.id:
            continue  # no need to tell yourself
        await notify(
            db,
            user_id=user_id,
            kind=NotificationKind.ASSIGNED,
            title=f"{user.name} assigned you as {ROLE_NAMES[role]} on {approved.label}",
            path=path,
            actor_id=user.id,
            send_email=partial(
                notifier.assigned_email,
                to=person.email,
                name=person.name,
                assigner=user.name,
                role=ROLE_NAMES[role],
                label=approved.label,
                path=path,
            ),
        )
    await db.commit()
    return await _assignments_read(db, approved, with_counts=True)
