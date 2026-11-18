"""Google sign-in and account linking. Needs Postgres. Google itself is faked."""

from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.core.oauth import oauth
from app.modules.auth.google import GoogleProfile, sign_in_with_google
from app.modules.auth.models import AuthIdentity
from app.modules.users import service as users_service
from tests.conftest import TEST_PASSWORD, UserFactory


def _profile(email: str = "ann@example.com", *, verified: bool = True) -> GoogleProfile:
    return GoogleProfile.from_userinfo(
        {
            "sub": "google-123",
            "email": email,
            "email_verified": verified,
            "name": "Ann Google",
            "picture": "https://example.com/ann.png",
        }
    )


async def test_new_google_user_is_created_verified(db: AsyncSession) -> None:
    user = await sign_in_with_google(db, _profile())
    await db.commit()

    assert user.email_verified
    assert not user.has_password
    assert user.image_url == "https://example.com/ann.png"
    identity = (await db.execute(select(AuthIdentity))).scalar_one()
    assert identity.user_id == user.id
    assert identity.provider_subject == "google-123"


async def test_google_links_to_verified_password_account(
    db: AsyncSession, make_user: UserFactory
) -> None:
    existing = await make_user("ann@example.com", verified=True)
    user = await sign_in_with_google(db, _profile())
    assert user.id == existing.id
    assert user.has_password  # password kept: the owner proved the email


async def test_google_removes_unverified_password(db: AsyncSession, make_user: UserFactory) -> None:
    # Someone signed up with Ann's email but never verified it
    squatter = await make_user("ann@example.com", verified=False)
    user = await sign_in_with_google(db, _profile())
    assert user.id == squatter.id
    assert user.email_verified
    assert not user.has_password  # the squatter's password no longer works


async def test_unverified_google_email_is_rejected(db: AsyncSession) -> None:
    with pytest.raises(AppError) as exc_info:
        await sign_in_with_google(db, _profile(verified=False))
    assert exc_info.value.status_code == 400


async def test_callback_signs_in_and_redirects(
    client: httpx.AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_authorize_access_token(request: Any) -> dict[str, Any]:
        return {
            "userinfo": {
                "sub": "google-999",
                "email": "ben@example.com",
                "email_verified": True,
                "name": "Ben",
            }
        }

    monkeypatch.setattr(oauth.google, "authorize_access_token", fake_authorize_access_token)

    response = await client.get("/v1/auth/google/callback")
    assert response.status_code == 302
    assert response.headers["location"] == "http://frontend.test/"
    assert "accessToken" in client.cookies

    me = (await client.get("/v1/auth/me")).json()
    assert me["email"] == "ben@example.com"
    assert me["linkedProviders"] == ["google"]
    assert me["hasPassword"] is False

    # Google-only users can add a password, then sign in with it too
    response = await client.post("/v1/auth/set-password", json={"newPassword": TEST_PASSWORD})
    assert response.status_code == 200
    assert await users_service.get_by_email(db, "ben@example.com") is not None
    response = await client.post(
        "/v1/auth/login", json={"email": "ben@example.com", "password": TEST_PASSWORD}
    )
    assert response.status_code == 200


async def test_callback_failure_redirects_to_login_with_error(
    client: httpx.AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_authorize_access_token(request: Any) -> dict[str, Any]:
        return {"userinfo": {"sub": "g-1", "email": "x@example.com", "email_verified": False}}

    monkeypatch.setattr(oauth.google, "authorize_access_token", fake_authorize_access_token)

    response = await client.get("/v1/auth/google/callback")
    assert response.status_code == 302
    assert response.headers["location"] == "http://frontend.test/login?error=google_failed"
