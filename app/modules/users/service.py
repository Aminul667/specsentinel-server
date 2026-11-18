import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User
from app.modules.users.schemas import UserRead, UserUpdate
from app.modules.workspaces.service import create_personal_workspace
from app.shared.enums import PlatformRole, UserStatus
from app.shared.pagination import Page, QueryParams
from app.shared.query_builder import paginate


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def get_by_id(db: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await db.get(User, user_id)


async def get_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == normalize_email(email)))
    return result.scalar_one_or_none()


async def get_active_user(db: AsyncSession, user_id: uuid.UUID) -> User | None:
    """The user if they exist, aren't deleted and aren't blocked."""
    user = await get_by_id(db, user_id)
    return user if user is not None and user.is_active else None


async def create_user(
    db: AsyncSession,
    *,
    email: str,
    name: str,
    password_hash: str | None = None,
    email_verified: bool = False,
    image_url: str | None = None,
    platform_role: PlatformRole = PlatformRole.USER,
) -> User:
    """Create a user and their personal workspace. The caller commits."""
    user = User(
        email=normalize_email(email),
        name=name,
        password_hash=password_hash,
        email_verified_at=datetime.now(UTC) if email_verified else None,
        image_url=image_url,
        platform_role=platform_role,
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    await db.flush()
    await create_personal_workspace(db, user)
    return user


async def update_profile(db: AsyncSession, user: User, data: UserUpdate) -> User:
    if data.name is not None:
        user.name = data.name
    await db.commit()
    return user


async def list_users(
    db: AsyncSession, params: QueryParams, *, status: UserStatus | None
) -> Page[UserRead]:
    rows, total = await paginate(
        db,
        select(User).where(User.deleted_at.is_(None)),
        params,
        searchable=[User.name, User.email],
        sortable={"createdAt": User.created_at, "name": User.name, "email": User.email},
        default_sort=User.created_at,
        filters={User.status: status},
    )
    return Page.create([UserRead.model_validate(row) for row in rows], total=total, params=params)
