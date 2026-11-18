from datetime import timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.exceptions.app_error import AppError
from app.core.security import (
    create_token,
    decode_token,
    hash_one_time_token,
    hash_password,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("a-long-password")
    assert hashed != "a-long-password"
    assert verify_password("a-long-password", hashed)
    assert not verify_password("wrong-password", hashed)


def test_token_roundtrip() -> None:
    token, jti, _ = create_token(
        subject="user-1", token_type="access", expires_delta=timedelta(minutes=5)
    )
    payload = decode_token(token, expected_type="access")
    assert payload["sub"] == "user-1"
    assert payload["jti"] == jti
    assert payload["type"] == "access"


def test_refresh_token_is_not_accepted_as_access_token() -> None:
    token, _, _ = create_token(
        subject="user-1", token_type="refresh", expires_delta=timedelta(minutes=5)
    )
    with pytest.raises(AppError) as exc_info:
        decode_token(token, expected_type="access")
    assert exc_info.value.status_code == 401


def test_expired_token_is_rejected() -> None:
    token, _, _ = create_token(
        subject="user-1", token_type="access", expires_delta=timedelta(seconds=-1)
    )
    with pytest.raises(AppError, match="expired"):
        decode_token(token, expected_type="access")


def test_token_signed_with_other_secret_is_rejected() -> None:
    forged = jwt.encode(
        {"sub": "user-1", "type": "access", "jti": "x", "iat": 0, "exp": 9_999_999_999},
        "a-different-secret-that-is-long-enough-for-hs256",
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(AppError):
        decode_token(forged, expected_type="access")


def test_one_time_token_hash_is_stable_and_not_the_token() -> None:
    assert hash_one_time_token("abc") == hash_one_time_token("abc")
    assert hash_one_time_token("abc") != "abc"
