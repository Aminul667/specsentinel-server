import uuid
from typing import Annotated

from fastapi import APIRouter, Path

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules.notifications.service import NotifierDep
from app.modules.programming import service
from app.modules.programming.schemas import (
    AssignmentRead,
    AssignmentsUpdate,
    MarksUpdate,
    MyWorkspaceRead,
    RowGroupCreate,
    RowGroupUpdate,
)
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["programming"], responses=ERROR_RESPONSES)

VersionNumber = Annotated[int, Path(ge=1)]
VERSION = "/specs/{spec_id}/versions/{number}"


@router.get(VERSION + "/workspace", response_model=MyWorkspaceRead)
async def get_my_workspace(
    spec_id: uuid.UUID, number: VersionNumber, user: CurrentUserModelDep, db: DbSession
) -> MyWorkspaceRead:
    """Your own private marks on an approved version: each variable's status, colour and note.

    The first time, they're carried over from the last approved version you marked (rows that
    changed since go back to To do).
    """
    return await service.my_workspace(db, user.id, spec_id, number)


@router.patch(VERSION + "/workspace/marks", response_model=MyWorkspaceRead)
async def update_my_marks(
    spec_id: uuid.UUID,
    number: VersionNumber,
    data: MarksUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> MyWorkspaceRead:
    """Set the status, colour, note or group of rows in your own workspace (fields left out
    are kept)."""
    return await service.update_marks(db, user.id, spec_id, number, data)


@router.post(VERSION + "/workspace/groups", response_model=MyWorkspaceRead, status_code=201)
async def create_my_group(
    spec_id: uuid.UUID,
    number: VersionNumber,
    data: RowGroupCreate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> MyWorkspaceRead:
    """Create a group in your own workspace (a name and a colour), optionally with rows in it.

    Rows already in another group move to this one.
    """
    return await service.create_group(db, user.id, spec_id, number, data)


@router.patch(VERSION + "/workspace/groups/{group_id}", response_model=MyWorkspaceRead)
async def update_my_group(
    spec_id: uuid.UUID,
    number: VersionNumber,
    group_id: uuid.UUID,
    data: RowGroupUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> MyWorkspaceRead:
    """Rename or recolour one of your groups."""
    return await service.update_group(db, user.id, spec_id, number, group_id, data)


@router.delete(VERSION + "/workspace/groups/{group_id}", response_model=MyWorkspaceRead)
async def delete_my_group(
    spec_id: uuid.UUID,
    number: VersionNumber,
    group_id: uuid.UUID,
    user: CurrentUserModelDep,
    db: DbSession,
) -> MyWorkspaceRead:
    """Delete one of your groups: its rows stay in your workspace, no longer grouped."""
    return await service.delete_group(db, user.id, spec_id, number, group_id)


@router.get(VERSION + "/assignments", response_model=list[AssignmentRead])
async def list_assignments(
    spec_id: uuid.UUID, number: VersionNumber, user: CurrentUserModelDep, db: DbSession
) -> list[AssignmentRead]:
    """Who is assigned to an approved version as main and QC programmer (owners also see
    each one's progress counts)."""
    return await service.list_assignments(db, user.id, spec_id, number)


@router.put(VERSION + "/assignments", response_model=list[AssignmentRead])
async def set_assignments(
    spec_id: uuid.UUID,
    number: VersionNumber,
    data: AssignmentsUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
    notifier: NotifierDep,
) -> list[AssignmentRead]:
    """Choose the main and QC programmers (owners only), among people who already have access.

    Replaces the list; the newly assigned get an email and a notification.
    """
    return await service.set_assignments(db, user, spec_id, number, data, notifier)
