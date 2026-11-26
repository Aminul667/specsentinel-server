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
    """Set the status, colour or note of rows in your own workspace (fields left out are kept)."""
    return await service.update_marks(db, user.id, spec_id, number, data)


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
