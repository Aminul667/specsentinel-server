"""Password hashing, JWT creation/verification and one-time token helpers."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from pwdlib import PasswordHash

from app.core.config import settings
from app.core.exceptions.app_error import AppError

TokenType = Literal["access", "refresh"]

_password_hasher = PasswordHash.recommended()  # Argon2id


# --- Passwords ---------------------------------------------------------------


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _password_hasher.verify(password, password_hash)


# Used when no user/password exists, so a failed login takes the same time
# whether or not the email is registered.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(16))


def verify_password_dummy() -> None:
    _password_hasher.verify("not-the-password", _DUMMY_PASSWORD_HASH)


# --- JWTs --------------------------------------------------------------------


def _secret_for(token_type: TokenType) -> str:
    secret = (
        settings.ACCESS_TOKEN_SECRET if token_type == "access" else settings.REFRESH_TOKEN_SECRET
    )
    return secret.get_secret_value()


def create_token(
    *,
    subject: str,
    token_type: TokenType,
    expires_delta: timedelta,
    jti: str | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, datetime]:
    """Create a signed JWT. Returns (token, jti, expires_at)."""
    now = datetime.now(UTC)
    expires_at = now + expires_delta
    token_id = jti or uuid.uuid4().hex
    payload: dict[str, Any] = {
        **(extra_claims or {}),
        "sub": subject,
        "type": token_type,
        "jti": token_id,
        "iat": now,
        "exp": expires_at,
    }
    token = jwt.encode(payload, _secret_for(token_type), algorithm=settings.JWT_ALGORITHM)
    return token, token_id, expires_at


def decode_token(token: str, *, expected_type: TokenType) -> dict[str, Any]:
    """Verify signature, expiry and token type. Raises AppError(401) when invalid."""
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            _secret_for(expected_type),
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "type", "jti", "iat", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "Your session has expired. Please sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(401, "Invalid authentication token.") from exc

    if payload.get("type") != expected_type:
        raise AppError(401, "Invalid authentication token.")
    return payload


# --- One-time tokens (email verification, password reset) ---------------------


def generate_one_time_token() -> str:
    """Random URL-safe token sent to the user. Only its hash is stored."""
    return secrets.token_urlsafe(32)


def hash_one_time_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
