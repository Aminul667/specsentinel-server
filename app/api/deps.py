"""Shared FastAPI dependencies (replace the Express auth middleware and `req.user`).

async def route(user: CurrentUserDep, db: DbSession): ...
@router.get(..., dependencies=[Depends(require_permission(Permission.USERS_MANAGE))])
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions.app_error import AppError
from app.core.security import decode_token
from app.modules.auth.cookies import ACCESS_TOKEN_COOKIE
from app.modules.auth.permissions import Permission
from app.modules.auth.schemas import CurrentUser
from app.modules.auth.service import build_current_user
from app.modules.users import service as users_service
from app.modules.users.models import User

DbSession = Annotated[AsyncSession, Depends(get_db)]

# Declared as security schemes so /docs shows the lock icon. They don't add parameters
# to the generated frontend client.
_cookie_scheme = APIKeyCookie(name=ACCESS_TOKEN_COOKIE, auto_error=False)
_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user_model(
    db: DbSession,
    cookie_token: Annotated[str | None, Depends(_cookie_scheme)],
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> User:
    """The signed-in user's database row. Accepts the access-token cookie (browser) or an
    `Authorization: Bearer` header (server-side calls, scripts)."""
    token = cookie_token or (bearer.credentials if bearer else None)
    if not token:
        raise AppError(401, "Not authenticated.")
    payload = decode_token(token, expected_type="access")
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AppError(401, "Invalid authentication token.") from exc
    user = await users_service.get_active_user(db, user_id)
    if user is None:
        raise AppError(401, "User not found or inactive.")
    return user


CurrentUserModelDep = Annotated[User, Depends(get_current_user_model)]


async def get_current_user(user: CurrentUserModelDep, db: DbSession) -> CurrentUser:
    return await build_current_user(db, user)


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require_permission(permission: Permission) -> Callable[..., Awaitable[CurrentUser]]:
    """Account-wide permission check (platform roles). Per-spec access is checked in the
    specs service, because it depends on the user's role on that spec."""

    async def checker(user: CurrentUserDep) -> CurrentUser:
        if permission not in user.permissions:
            raise AppError(403, "You do not have permission to perform this action.")
        return user

    return checker
