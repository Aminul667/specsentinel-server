import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUserModelDep, DbSession, require_permission
from app.modules.admin import service
from app.modules.admin.schemas import PlatformStats, UserRoleUpdate, UserStatusUpdate
from app.modules.auth.permissions import Permission
from app.modules.notifications.service import NotifierDep
from app.modules.users.schemas import UserRead
from app.shared.enums import PlatformRole, UserStatus
from app.shared.pagination import Page, QueryParams, query_params
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(prefix="/admin", tags=["admin"], responses=ERROR_RESPONSES)

_MANAGE_USERS = [Depends(require_permission(Permission.USERS_MANAGE))]


@router.get(
    "/stats",
    response_model=PlatformStats,
    dependencies=[Depends(require_permission(Permission.ADMIN_VIEW))],
)
async def get_stats(db: DbSession) -> PlatformStats:
    """The platform's numbers (admins only): users, how much content (counts only, never
    names or contents) and sign-ups per day over the last 30 days."""
    return await service.platform_stats(db)


@router.get("/users", response_model=Page[UserRead], dependencies=_MANAGE_USERS)
async def list_users(
    db: DbSession,
    params: Annotated[QueryParams, Depends(query_params)],
    status: Annotated[UserStatus | None, Query()] = None,
    role: Annotated[PlatformRole | None, Query()] = None,
) -> Page[UserRead]:
    """All users (admins only). Search by name or email; filter by status and role."""
    return await service.list_users(db, params, status=status, role=role)


@router.put("/users/{user_id}/status", response_model=UserRead, dependencies=_MANAGE_USERS)
async def set_user_status(
    user_id: uuid.UUID, data: UserStatusUpdate, actor: CurrentUserModelDep, db: DbSession
) -> UserRead:
    """Block a user (signed out everywhere, can't sign in) or unblock them.

    Only a super admin blocks an admin; nobody blocks themselves or the last super admin.
    """
    return await service.set_status(db, actor, user_id, data.status)


@router.put(
    "/users/{user_id}/role",
    response_model=UserRead,
    dependencies=[Depends(require_permission(Permission.ROLES_MANAGE))],
)
async def set_user_role(
    user_id: uuid.UUID, data: UserRoleUpdate, actor: CurrentUserModelDep, db: DbSession
) -> UserRead:
    """Change someone's account role: user, admin or super admin (super admins only).

    Nobody changes their own role, and the last super admin stays one.
    """
    return await service.set_role(db, actor, user_id, data.role)


@router.post("/users/{user_id}/resend-verification", status_code=204, dependencies=_MANAGE_USERS)
async def resend_user_verification(
    user_id: uuid.UUID, actor: CurrentUserModelDep, db: DbSession, notifier: NotifierDep
) -> None:
    """Email a new verification link to a user who hasn't verified their email yet."""
    await service.resend_verification(db, actor, user_id, notifier)
