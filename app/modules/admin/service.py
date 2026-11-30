"""Platform administration: the users, and who's an admin.

Rules: nobody blocks themselves or changes their own role; only a super admin (roles:manage)
blocks an admin or super admin, or changes roles; the last active super admin can't be
blocked or demoted, so someone can always manage the platform.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules.admin.schemas import ContentCounts, DayCount, PlatformStats, UserCounts
from app.modules.auth import service as auth_service
from app.modules.auth.permissions import Permission, platform_permissions
from app.modules.notifications.service import Notifier
from app.modules.projects.models import Project
from app.modules.specs.models import Spec, SpecVersion
from app.modules.studies.models import Study
from app.modules.users.models import User
from app.modules.users.schemas import UserRead
from app.shared.enums import PlatformRole, SpecVersionStatus, UserStatus
from app.shared.pagination import Page, QueryParams
from app.shared.query_builder import paginate


async def list_users(
    db: AsyncSession,
    params: QueryParams,
    *,
    status: UserStatus | None,
    role: PlatformRole | None,
) -> Page[UserRead]:
    rows, total = await paginate(
        db,
        select(User).where(User.deleted_at.is_(None)),
        params,
        searchable=[User.name, User.email],
        sortable={"createdAt": User.created_at, "name": User.name, "email": User.email},
        default_sort=User.created_at,
        filters={User.status: status, User.platform_role: role},
    )
    return Page.create([UserRead.model_validate(row) for row in rows], total=total, params=params)


async def _target(db: AsyncSession, actor: User, user_id: uuid.UUID, action: str) -> User:
    user = await db.get(User, user_id)
    if user is None or user.is_deleted:
        raise AppError(404, "User not found.")
    if user.id == actor.id:
        raise AppError(409, f"You can't {action} yourself.")
    return user


async def _keep_a_super_admin(db: AsyncSession, user: User) -> None:
    """Refuse to block or demote the only active super admin."""
    if user.platform_role != PlatformRole.SUPER_ADMIN or user.status != UserStatus.ACTIVE:
        return
    others = await db.scalar(
        select(func.count())
        .select_from(User)
        .where(
            User.platform_role == PlatformRole.SUPER_ADMIN,
            User.status == UserStatus.ACTIVE,
            User.deleted_at.is_(None),
            User.id != user.id,
        )
    )
    if not others:
        raise AppError(409, f"{user.name} is the only super admin: make someone else one first.")


async def set_status(
    db: AsyncSession, actor: User, user_id: uuid.UUID, status: UserStatus
) -> UserRead:
    """Block (signed out everywhere) or unblock a user."""
    verb = "block" if status == UserStatus.BLOCKED else "unblock"
    user = await _target(db, actor, user_id, verb)
    can_manage_admins = Permission.ROLES_MANAGE in platform_permissions(actor.platform_role)
    if user.platform_role != PlatformRole.USER and not can_manage_admins:
        raise AppError(403, f"Only a super admin can {verb} an admin.")
    if status == UserStatus.BLOCKED:
        await _keep_a_super_admin(db, user)
    user.status = status
    if status == UserStatus.BLOCKED:
        await auth_service.revoke_all_sessions(db, user.id)
    await db.commit()
    return UserRead.model_validate(user)


async def set_role(
    db: AsyncSession, actor: User, user_id: uuid.UUID, role: PlatformRole
) -> UserRead:
    """Change someone's account role (super admins only, checked by the route)."""
    user = await _target(db, actor, user_id, "change the role of")
    if role != PlatformRole.SUPER_ADMIN:
        await _keep_a_super_admin(db, user)
    user.platform_role = role
    await db.commit()
    return UserRead.model_validate(user)


async def resend_verification(
    db: AsyncSession, actor: User, user_id: uuid.UUID, notifier: Notifier
) -> None:
    """Email a new verification link to someone who hasn't verified their email."""
    user = await _target(db, actor, user_id, "send a verification email to")
    if user.email_verified:
        raise AppError(409, f"{user.email} is verified already.")
    if not user.is_active:
        raise AppError(409, f"{user.name} is blocked: unblock them first.")
    await auth_service.resend_verification(db, user.email, notifier)


SIGNUP_DAYS = 30


async def platform_stats(db: AsyncSession, now: datetime | None = None) -> PlatformStats:
    """Counts only: how many users and how much content, never names or contents."""
    now = now or datetime.now(UTC)
    live = User.deleted_at.is_(None)

    async def count(*where: ColumnElement[bool]) -> int:
        return await db.scalar(select(func.count()).select_from(User).where(live, *where)) or 0

    users = UserCounts(
        total=await count(),
        new_last_7_days=await count(User.created_at >= now - timedelta(days=7)),
        new_last_30_days=await count(User.created_at >= now - timedelta(days=30)),
        active_last_30_days=await count(User.last_login_at >= now - timedelta(days=30)),
        unverified=await count(User.email_verified_at.is_(None)),
        blocked=await count(User.status == UserStatus.BLOCKED),
        admins=await count(User.platform_role.in_([PlatformRole.ADMIN, PlatformRole.SUPER_ADMIN])),
    )

    live_specs = (
        select(Spec.id)
        .join(Study, Study.id == Spec.study_id)
        .join(Project, Project.id == Study.project_id)
        .where(Spec.deleted_at.is_(None), Study.deleted_at.is_(None), Project.deleted_at.is_(None))
    )
    by_status = dict(
        (
            await db.execute(
                select(SpecVersion.status, func.count())
                .where(SpecVersion.spec_id.in_(live_specs))
                .group_by(SpecVersion.status)
            )
        ).all()
    )
    content = ContentCounts(
        projects=await db.scalar(
            select(func.count()).select_from(Project).where(Project.deleted_at.is_(None))
        )
        or 0,
        studies=await db.scalar(
            select(func.count())
            .select_from(Study)
            .join(Project, Project.id == Study.project_id)
            .where(Study.deleted_at.is_(None), Project.deleted_at.is_(None))
        )
        or 0,
        specifications=await db.scalar(select(func.count()).select_from(live_specs.subquery()))
        or 0,
        versions=sum(by_status.values()),
        versions_in_review=by_status.get(SpecVersionStatus.IN_REVIEW, 0),
        versions_approved=by_status.get(SpecVersionStatus.APPROVED, 0),
    )

    first = (now - timedelta(days=SIGNUP_DAYS - 1)).date()
    day = func.date(func.timezone("UTC", User.created_at))
    per_day = dict(
        (
            await db.execute(
                select(day, func.count())
                .where(live, User.created_at >= datetime.combine(first, datetime.min.time(), UTC))
                .group_by(day)
            )
        ).all()
    )
    signups = [
        DayCount(day=first + timedelta(days=i), count=per_day.get(first + timedelta(days=i), 0))
        for i in range(SIGNUP_DAYS)
    ]
    return PlatformStats(users=users, content=content, signups=signups)
