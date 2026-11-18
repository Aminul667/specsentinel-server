"""Google sign-in: find or create the user and link the Google identity.

Account-linking rules (one email can use both password and Google):
- Known Google account (by `sub`)             → sign in that user.
- New Google account, no user with the email  → create user (verified, no password).
- New Google account, VERIFIED user           → link Google to that user.
- New Google account, UNVERIFIED user         → mark verified and REMOVE the unverified
  password: whoever set it never proved they own the email (pre-hijacking protection).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules.auth.models import AuthIdentity
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.shared.enums import AuthProvider


@dataclass(frozen=True)
class GoogleProfile:
    subject: str
    email: str
    email_verified: bool
    name: str | None
    picture: str | None

    @classmethod
    def from_userinfo(cls, userinfo: Mapping[str, Any]) -> "GoogleProfile":
        subject = userinfo.get("sub")
        email = userinfo.get("email")
        if not isinstance(subject, str) or not isinstance(email, str):
            raise AppError(400, "Google did not return the account details we need.")
        name = userinfo.get("name")
        picture = userinfo.get("picture")
        return cls(
            subject=subject,
            email=users_service.normalize_email(email),
            email_verified=userinfo.get("email_verified") is True,
            name=name if isinstance(name, str) else None,
            picture=picture if isinstance(picture, str) else None,
        )


async def _identity_by_subject(db: AsyncSession, subject: str) -> AuthIdentity | None:
    return (
        await db.execute(
            select(AuthIdentity).where(
                AuthIdentity.provider == AuthProvider.GOOGLE,
                AuthIdentity.provider_subject == subject,
            )
        )
    ).scalar_one_or_none()


async def _identity_for_user(db: AsyncSession, user: User) -> AuthIdentity | None:
    return (
        await db.execute(
            select(AuthIdentity).where(
                AuthIdentity.user_id == user.id, AuthIdentity.provider == AuthProvider.GOOGLE
            )
        )
    ).scalar_one_or_none()


async def sign_in_with_google(db: AsyncSession, profile: GoogleProfile) -> User:
    """Returns the user to sign in. Flushes but doesn't commit (start_session commits)."""
    if not profile.email_verified:
        raise AppError(400, "Your Google email address is not verified.")

    now = datetime.now(UTC)
    identity = await _identity_by_subject(db, profile.subject)

    if identity is not None:
        user = await users_service.get_by_id(db, identity.user_id)
        if user is None or user.is_deleted:
            raise AppError(403, "This account is no longer available.")
        identity.email = profile.email
        identity.last_used_at = now
    else:
        existing = await users_service.get_by_email(db, profile.email)
        if existing is not None:
            if existing.is_deleted:
                raise AppError(403, "This account is no longer available.")
            if await _identity_for_user(db, existing) is not None:
                raise AppError(409, "This account is linked to a different Google account.")
            if existing.email_verified_at is None:
                existing.password_hash = None
                existing.email_verified_at = now
            user = existing
        else:
            user = await users_service.create_user(
                db,
                email=profile.email,
                name=profile.name or profile.email.split("@")[0],
                email_verified=True,
                image_url=profile.picture,
            )
        db.add(
            AuthIdentity(
                user_id=user.id,
                provider=AuthProvider.GOOGLE,
                provider_subject=profile.subject,
                email=profile.email,
                last_used_at=now,
            )
        )

    if user.image_url is None and profile.picture:
        user.image_url = profile.picture
    await db.flush()
    return user


async def unlink_google(db: AsyncSession, user: User) -> None:
    if user.password_hash is None:
        raise AppError(400, "Set a password before unlinking Google, or you couldn't sign in.")
    result = cast(
        CursorResult[Any],
        await db.execute(
            delete(AuthIdentity).where(
                AuthIdentity.user_id == user.id, AuthIdentity.provider == AuthProvider.GOOGLE
            )
        ),
    )
    if result.rowcount == 0:
        raise AppError(404, "No Google account is linked.")
    await db.commit()
