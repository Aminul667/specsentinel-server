from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, UploadFile

from app.api.deps import CurrentUserModelDep, DbSession, require_permission
from app.core.rate_limit import IMAGE_UPLOAD_LIMIT, limiter
from app.core.storage import OptionalStorageDep, StorageDep
from app.modules.auth.permissions import Permission
from app.modules.auth.schemas import CurrentUser
from app.modules.auth.service import build_current_user
from app.modules.users import service
from app.modules.users.images import MAX_IMAGE_BYTES
from app.modules.users.schemas import UserRead, UserUpdate
from app.shared.enums import UserStatus
from app.shared.pagination import Page, QueryParams, query_params
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(prefix="/users", tags=["users"], responses=ERROR_RESPONSES)


@router.patch("/me", response_model=CurrentUser)
async def update_me(data: UserUpdate, user: CurrentUserModelDep, db: DbSession) -> CurrentUser:
    """Update the current user's profile."""
    updated = await service.update_profile(db, user, data)
    return await build_current_user(db, updated)


@router.put("/me/image", response_model=CurrentUser)
@limiter.limit(IMAGE_UPLOAD_LIMIT)
async def upload_my_image(
    request: Request,
    file: UploadFile,
    user: CurrentUserModelDep,
    db: DbSession,
    storage: StorageDep,
) -> CurrentUser:
    """Upload your profile image (JPEG, PNG or WebP, up to 5 MB).

    It's cropped to a square, shrunk to 256x256 and stored; it replaces the one you had.
    """
    data = await file.read(MAX_IMAGE_BYTES + 1)
    updated = await service.set_image(db, user, data, storage)
    return await build_current_user(db, updated)


@router.delete("/me/image", response_model=CurrentUser)
async def remove_my_image(
    user: CurrentUserModelDep, db: DbSession, storage: OptionalStorageDep
) -> CurrentUser:
    """Remove your profile image: your initials show instead."""
    updated = await service.remove_image(db, user, storage)
    return await build_current_user(db, updated)


@router.get(
    "",
    response_model=Page[UserRead],
    dependencies=[Depends(require_permission(Permission.USERS_MANAGE))],
)
async def list_users(
    db: DbSession,
    params: Annotated[QueryParams, Depends(query_params)],
    status: Annotated[UserStatus | None, Query()] = None,
) -> Page[UserRead]:
    """All users (platform admins only). Search by name/email, filter by status."""
    return await service.list_users(db, params, status=status)
