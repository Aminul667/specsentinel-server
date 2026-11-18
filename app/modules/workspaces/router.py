from fastapi import APIRouter

from app.api.deps import CurrentUserDep, DbSession
from app.modules.workspaces import service
from app.modules.workspaces.schemas import WorkspaceRead
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(prefix="/workspaces", tags=["workspaces"], responses=ERROR_RESPONSES)


@router.get("", response_model=list[WorkspaceRead])
async def list_my_workspaces(user: CurrentUserDep, db: DbSession) -> list[WorkspaceRead]:
    """Workspaces the current user belongs to (for now: their personal workspace)."""
    return await service.list_for_user(db, user.id)
