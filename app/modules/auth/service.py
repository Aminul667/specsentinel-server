"""Authentication logic: sessions (access + refresh tokens), sign-up, email verification,
password login, password reset/change.

Google sign-in lives in `google.py`. Routers handle cookies; this module never touches HTTP.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.app_error import AppError
from app.core.security import (
    create_token,
    decode_token,
    generate_one_time_token,
    hash_one_time_token,
    hash_password,
    verify_password,
    verify_password_dummy,
)
from app.modules.auth.models import AuthIdentity, AuthToken, RefreshToken
from app.modules.auth.permissions import platform_permissions
from app.modules.auth.schemas import CurrentUser, SignupRequest
from app.modules.notifications.service import Notifier
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.shared.enums import AuthTokenType, UserStatus

logger = logging.getLogger("app.auth")

INVALID_CREDENTIALS = "Invalid email or password."
INVALID_LINK = "This link is invalid or has expired."
SESSION_INVALID = "Your session is no longer valid. Please sign in again."


@dataclass(frozen=True)
class ClientInfo:
    user_agent: str | None
    ip_address: str | None


@dataclass(frozen=True)
class SessionTokens:
    access_token: str
    refresh_token: str


class RefreshRaceError(AppError):
    """The refresh token was just rotated by a parallel request (e.g. another tab).
    The browser already has the new cookies, so the client should retry its request."""

    def __init__(self) -> None:
        super().__init__(409, "Session was refreshed by another request. Retry the request.")


def _now() -> datetime:
    return datetime.now(UTC)


# --- Current user ---------------------------------------------------------------


async def build_current_user(db: AsyncSession, user: User) -> CurrentUser:
    providers = (
        (await db.execute(select(AuthIdentity.provider).where(AuthIdentity.user_id == user.id)))
        .scalars()
        .all()
    )
    return CurrentUser(
        id=user.id,
        email=user.email,
        name=user.name,
        image_url=user.image_url,
        phone=user.phone,
        email_verified=user.email_verified,
        has_password=user.has_password,
        platform_role=user.platform_role,
        linked_providers=sorted(providers),
        permissions=sorted(platform_permissions(user.platform_role)),
    )


# --- Sessions -------------------------------------------------------------------


async def _issue_tokens(
    db: AsyncSession, user: User, client: ClientInfo, *, family_id: uuid.UUID | None = None
) -> tuple[SessionTokens, str]:
    """Create an access + refresh token pair and store the refresh token. Returns (tokens, jti)."""
    access_token, _, _ = create_token(
        subject=str(user.id),
        token_type="access",
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    refresh_token, jti, expires_at = create_token(
        subject=str(user.id),
        token_type="refresh",
        expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(
        RefreshToken(
            user_id=user.id,
            jti=jti,
            family_id=family_id or uuid.uuid4(),
            expires_at=expires_at,
            user_agent=client.user_agent[:512] if client.user_agent else None,
            ip_address=client.ip_address,
        )
    )
    return SessionTokens(access_token, refresh_token), jti


def _ensure_can_sign_in(user: User) -> None:
    if user.is_deleted:
        raise AppError(401, INVALID_CREDENTIALS, code="invalid_credentials")
    if user.status == UserStatus.BLOCKED:
        raise AppError(
            403, "This account has been blocked. Please contact support.", code="account_blocked"
        )


async def start_session(db: AsyncSession, user: User, client: ClientInfo) -> SessionTokens:
    """Sign the user in: new session (refresh-token family). Commits."""
    _ensure_can_sign_in(user)
    user.last_login_at = _now()
    tokens, _ = await _issue_tokens(db, user, client)
    await db.commit()
    return tokens


async def refresh_session(
    db: AsyncSession, raw_refresh_token: str, client: ClientInfo
) -> tuple[User, SessionTokens]:
    """Rotate a refresh token: revoke it and issue a new pair in the same family.

    Presenting an already-revoked token means it was copied (stolen): the whole family
    is revoked, signing that session out everywhere. Exception: a token revoked only
    seconds ago by a parallel refresh (another tab) gets RefreshRaceError instead.
    """
    payload = decode_token(raw_refresh_token, expected_type="refresh")
    row = (
        await db.execute(
            select(RefreshToken).where(RefreshToken.jti == payload["jti"]).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise AppError(401, SESSION_INVALID)

    now = _now()
    if row.revoked_at is not None:
        grace = timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS)
        if row.replaced_by_jti is not None and now - row.revoked_at <= grace:
            raise RefreshRaceError()
        await _revoke_family(db, row.family_id, now)
        await db.commit()
        logger.warning("Refresh token reuse detected; family %s revoked", row.family_id)
        raise AppError(401, SESSION_INVALID)

    if row.expires_at <= now:
        raise AppError(401, SESSION_INVALID)

    user = await users_service.get_active_user(db, row.user_id)
    if user is None:
        await _revoke_family(db, row.family_id, now)
        await db.commit()
        raise AppError(401, SESSION_INVALID)

    tokens, new_jti = await _issue_tokens(db, user, client, family_id=row.family_id)
    row.revoked_at = now
    row.replaced_by_jti = new_jti
    await db.commit()
    return user, tokens


async def _revoke_family(db: AsyncSession, family_id: uuid.UUID, now: datetime) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def revoke_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Sign the user out on every device. The caller commits."""
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def end_session(db: AsyncSession, raw_refresh_token: str | None) -> None:
    """Logout: revoke this device's session. Never fails (logout always succeeds)."""
    if not raw_refresh_token:
        return
    try:
        payload = decode_token(raw_refresh_token, expected_type="refresh")
    except AppError:
        return
    row = (
        await db.execute(select(RefreshToken).where(RefreshToken.jti == payload["jti"]))
    ).scalar_one_or_none()
    if row is not None:
        await _revoke_family(db, row.family_id, _now())
        await db.commit()


# --- One-time tokens --------------------------------------------------------------


async def _create_one_time_token(
    db: AsyncSession, user: User, token_type: AuthTokenType, ttl: timedelta
) -> str:
    """Create a token (only its hash is stored) and invalidate older unused ones."""
    now = _now()
    await db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user.id,
            AuthToken.type == token_type,
            AuthToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    raw = generate_one_time_token()
    db.add(
        AuthToken(
            user_id=user.id,
            type=token_type,
            token_hash=hash_one_time_token(raw),
            expires_at=now + ttl,
        )
    )
    return raw


async def _consume_one_time_token(
    db: AsyncSession, raw_token: str, token_type: AuthTokenType
) -> User:
    row = (
        await db.execute(
            select(AuthToken)
            .where(
                AuthToken.token_hash == hash_one_time_token(raw_token),
                AuthToken.type == token_type,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    now = _now()
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise AppError(400, INVALID_LINK)
    row.used_at = now
    user = await users_service.get_by_id(db, row.user_id)
    if user is None or user.is_deleted:
        raise AppError(400, INVALID_LINK)
    return user


def _verification_ttl() -> timedelta:
    return timedelta(hours=settings.EMAIL_VERIFY_TOKEN_EXPIRE_HOURS)


def _reset_ttl() -> timedelta:
    return timedelta(minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES)


# --- Sign-up & email verification ---------------------------------------------------


async def signup(db: AsyncSession, data: SignupRequest, notifier: Notifier) -> User | None:
    """Create an account and send a verification email.

    REQUIRE_EMAIL_VERIFICATION on: returns None. The response looks the same whether or
    not the email is registered, so sign-up can't be used to discover accounts.
    Off: returns the new user to sign in right away. A registered email gets a 409.
    """
    existing = await users_service.get_by_email(db, data.email)
    if existing is not None:
        if not settings.REQUIRE_EMAIL_VERIFICATION:
            raise AppError(409, "An account with this email already exists. Please sign in.")
        if existing.is_deleted:
            return None
        if not existing.email_verified and existing.has_password:
            # Unfinished sign-up: send a fresh verification link
            token = await _create_one_time_token(
                db, existing, AuthTokenType.EMAIL_VERIFICATION, _verification_ttl()
            )
            await db.commit()
            notifier.verification_email(
                to=existing.email, name=existing.name, token=token, next_path=data.next
            )
        else:
            notifier.account_exists_email(to=existing.email, name=existing.name)
        return None

    user = await users_service.create_user(
        db, email=data.email, name=data.name, password_hash=hash_password(data.password)
    )
    token = await _create_one_time_token(
        db, user, AuthTokenType.EMAIL_VERIFICATION, _verification_ttl()
    )
    await db.commit()
    notifier.verification_email(to=user.email, name=user.name, token=token, next_path=data.next)
    return None if settings.REQUIRE_EMAIL_VERIFICATION else user


async def verify_email(db: AsyncSession, raw_token: str) -> User:
    user = await _consume_one_time_token(db, raw_token, AuthTokenType.EMAIL_VERIFICATION)
    if user.email_verified_at is None:
        user.email_verified_at = _now()
    await db.commit()
    return user


async def resend_verification(
    db: AsyncSession, email: str, notifier: Notifier, next_path: str | None = None
) -> None:
    user = await users_service.get_by_email(db, email)
    if user is None or user.email_verified or not user.is_active:
        return
    token = await _create_one_time_token(
        db, user, AuthTokenType.EMAIL_VERIFICATION, _verification_ttl()
    )
    await db.commit()
    notifier.verification_email(to=user.email, name=user.name, token=token, next_path=next_path)


# --- Password login ----------------------------------------------------------------


async def authenticate(db: AsyncSession, email: str, password: str) -> User:
    user = await users_service.get_by_email(db, email)
    if user is None or user.password_hash is None:
        verify_password_dummy()  # same timing as a real check
        raise AppError(401, INVALID_CREDENTIALS, code="invalid_credentials")
    if not verify_password(password, user.password_hash):
        raise AppError(401, INVALID_CREDENTIALS, code="invalid_credentials")
    _ensure_can_sign_in(user)
    if settings.REQUIRE_EMAIL_VERIFICATION and not user.email_verified:
        raise AppError(
            403,
            "Please verify your email address before signing in.",
            code="email_not_verified",
        )
    return user


# --- Passwords -----------------------------------------------------------------------


async def forgot_password(db: AsyncSession, email: str, notifier: Notifier) -> None:
    """Always succeeds from the caller's view (doesn't reveal whether the email exists)."""
    user = await users_service.get_by_email(db, email)
    if user is None or not user.is_active:
        return
    token = await _create_one_time_token(db, user, AuthTokenType.PASSWORD_RESET, _reset_ttl())
    await db.commit()
    notifier.password_reset_email(to=user.email, name=user.name, token=token)


async def reset_password(db: AsyncSession, raw_token: str, new_password: str) -> None:
    user = await _consume_one_time_token(db, raw_token, AuthTokenType.PASSWORD_RESET)
    user.password_hash = hash_password(new_password)
    if user.email_verified_at is None:
        user.email_verified_at = _now()  # the reset link proves they own the email
    await revoke_all_sessions(db, user.id)
    await db.commit()


async def change_password(
    db: AsyncSession, user: User, current_password: str, new_password: str
) -> None:
    """Change password and sign out all other sessions. The router starts a new one."""
    if user.password_hash is None:
        raise AppError(400, "Your account has no password yet. Use set-password instead.")
    if not verify_password(current_password, user.password_hash):
        raise AppError(400, "Current password is incorrect.")
    user.password_hash = hash_password(new_password)
    await revoke_all_sessions(db, user.id)
    await db.commit()


async def set_password(db: AsyncSession, user: User, new_password: str) -> None:
    """Add a password to an account that only signs in with Google."""
    if user.password_hash is not None:
        raise AppError(400, "Your account already has a password. Use change-password instead.")
    user.password_hash = hash_password(new_password)
    await db.commit()
