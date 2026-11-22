"""Email + password: sign-up, verification, login, logout, password reset. Needs Postgres."""

from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.notifications.email import OutgoingEmail
from tests.conftest import TEST_PASSWORD, UserFactory, token_from_email

NEW_PASSWORD = "an-even-better-password"


async def test_signup_verify_login_logout(
    client: httpx.AsyncClient, db: AsyncSession, outbox: list[Any]
) -> None:
    response = await client.post(
        "/v1/auth/signup",
        json={"name": "Ann", "email": "Ann@Example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    assert response.json()["verificationRequired"] is True
    assert response.json().get("user") is None
    assert "accessToken" not in client.cookies
    assert len(outbox) == 1
    assert outbox[0].template_name == "verify_email"
    assert outbox[0].to == "ann@example.com"

    # Can't sign in before verifying
    response = await client.post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": TEST_PASSWORD}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "email_not_verified"

    # Verifying signs the user in
    response = await client.post(
        "/v1/auth/verify-email", json={"token": token_from_email(outbox[0])}
    )
    assert response.status_code == 200
    me = response.json()
    assert me["emailVerified"] is True
    assert me["hasPassword"] is True
    assert "accessToken" in client.cookies
    assert "refreshToken" in client.cookies
    assert client.cookies["signedIn"] == "1"  # session hint for the frontend

    # The verification link works only once
    response = await client.post(
        "/v1/auth/verify-email", json={"token": token_from_email(outbox[0])}
    )
    assert response.status_code == 400

    assert (await client.get("/v1/auth/me")).status_code == 200

    # A personal workspace was created
    workspaces = (await client.get("/v1/workspaces")).json()
    assert [w["type"] for w in workspaces] == ["personal"]
    assert workspaces[0]["role"] == "owner"

    assert (await client.post("/v1/auth/logout")).status_code == 204
    assert "signedIn" not in client.cookies
    assert (await client.get("/v1/auth/me")).status_code == 401


async def test_signup_with_existing_email_does_not_reveal_it(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[Any]
) -> None:
    await make_user("ann@example.com")
    response = await client.post(
        "/v1/auth/signup",
        json={"name": "Someone", "email": "ann@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200  # same as a new sign-up
    assert response.json()["verificationRequired"] is True
    assert [email.template_name for email in outbox] == ["account_exists"]


async def test_wrong_password_and_unknown_email_look_the_same(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    wrong = await client.post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": "wrong-password"}
    )
    unknown = await client.post(
        "/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["message"] == unknown.json()["message"] == "Invalid email or password."
    assert wrong.json()["code"] == unknown.json()["code"] == "invalid_credentials"


async def test_forgot_and_reset_password(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[Any]
) -> None:
    await make_user("ann@example.com")

    response = await client.post("/v1/auth/forgot-password", json={"email": "ann@example.com"})
    assert response.status_code == 202
    # Unknown emails get the same response and no email
    response = await client.post("/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    assert response.status_code == 202
    assert [email.template_name for email in outbox] == ["reset_password"]

    response = await client.post(
        "/v1/auth/reset-password",
        json={"token": token_from_email(outbox[0]), "newPassword": NEW_PASSWORD},
    )
    assert response.status_code == 204

    old = await client.post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": TEST_PASSWORD}
    )
    new = await client.post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": NEW_PASSWORD}
    )
    assert old.status_code == 401
    assert new.status_code == 200


async def test_change_password_requires_current_password(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await client.post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": TEST_PASSWORD}
    )

    response = await client.post(
        "/v1/auth/change-password",
        json={"currentPassword": "wrong-password", "newPassword": NEW_PASSWORD},
    )
    assert response.status_code == 400

    response = await client.post(
        "/v1/auth/change-password",
        json={"currentPassword": TEST_PASSWORD, "newPassword": NEW_PASSWORD},
    )
    assert response.status_code == 200
    assert (await client.get("/v1/auth/me")).status_code == 200  # still signed in


async def test_short_password_is_rejected(client: httpx.AsyncClient, db: AsyncSession) -> None:
    response = await client.post(
        "/v1/auth/signup", json={"name": "Ann", "email": "ann@example.com", "password": "short"}
    )
    assert response.status_code == 422
    assert response.json()["errorSources"][0]["path"] == "password"


# --- REQUIRE_EMAIL_VERIFICATION=false ---------------------------------------------------


@pytest.fixture
def verification_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", False)


@pytest.mark.usefixtures("verification_optional")
async def test_optional_verification_signs_in_at_signup(
    client: httpx.AsyncClient, db: AsyncSession, outbox: list[Any]
) -> None:
    response = await client.post(
        "/v1/auth/signup",
        json={"name": "Ann", "email": "ann@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["verificationRequired"] is False
    assert body["user"]["email"] == "ann@example.com"
    assert body["user"]["emailVerified"] is False
    assert "accessToken" in client.cookies
    # A verification email is still sent, so the user can verify later
    assert [email.template_name for email in outbox] == ["verify_email"]

    # Unverified users can sign in
    await client.post("/v1/auth/logout")
    response = await client.post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": TEST_PASSWORD}
    )
    assert response.status_code == 200

    # ...and can still verify later
    response = await client.post(
        "/v1/auth/verify-email", json={"token": token_from_email(outbox[0])}
    )
    assert response.json()["emailVerified"] is True


@pytest.mark.usefixtures("verification_optional")
async def test_optional_verification_rejects_duplicate_email(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[Any]
) -> None:
    await make_user("ann@example.com")
    response = await client.post(
        "/v1/auth/signup",
        json={"name": "Someone", "email": "ann@example.com", "password": TEST_PASSWORD},
    )
    assert response.status_code == 409
    assert outbox == []


async def test_verification_link_leads_back_to_a_page(
    client: httpx.AsyncClient, outbox: list[OutgoingEmail]
) -> None:
    """Signing up from an invitation: the link in the email returns to it after verifying."""
    body = {"name": "Ben", "email": "ben@example.com", "password": TEST_PASSWORD}
    response = await client.post("/v1/auth/signup", json={**body, "next": "/invitations/abc"})
    assert response.status_code == 200, response.text
    link = urlparse(str(outbox[-1].context["link"]))
    assert parse_qs(link.query)["next"] == ["/invitations/abc"]

    # Resending keeps it
    await client.post(
        "/v1/auth/resend-verification",
        json={"email": "ben@example.com", "next": "/invitations/abc"},
    )
    assert parse_qs(urlparse(str(outbox[-1].context["link"])).query)["next"] == ["/invitations/abc"]

    # Only paths inside the app: never another site
    for bad in ("https://evil.example", "//evil.example", r"/\evil.example", "/a b"):
        response = await client.post("/v1/auth/signup", json={**body, "next": bad})
        assert response.status_code == 422, bad
