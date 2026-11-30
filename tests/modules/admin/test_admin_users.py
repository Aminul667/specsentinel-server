"""The admin area's user management: listing, blocking, roles, verification emails.
Needs Postgres."""

from typing import Any

import httpx

from app.shared.enums import PlatformRole
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import signed_in


async def _ids(client: httpx.AsyncClient) -> dict[str, str]:
    users = (await client.get("/v1/admin/users", params={"limit": 50})).json()["data"]
    return {user["email"]: user["id"] for user in users}


async def test_only_admins_reach_the_user_list(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    assert (await client.get("/v1/admin/users")).status_code == 403
    me = (await client.get("/v1/auth/me")).json()
    assert me["permissions"] == []


async def test_admins_search_filter_and_page_through_users(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("admin@example.com", role=PlatformRole.ADMIN, name="Admin")
    await make_user("ann@example.com", name="Ann")
    await make_user("ben@example.com", name="Ben")
    await login(client, "admin@example.com")
    assert (await client.get("/v1/auth/me")).json()["permissions"] == ["admin:view", "users:manage"]

    body = (await client.get("/v1/admin/users", params={"searchTerm": "ann"})).json()
    assert [user["email"] for user in body["data"]] == ["ann@example.com"]
    assert body["meta"] == {"page": 1, "limit": 20, "total": 1, "totalPages": 1}

    body = (
        await client.get(
            "/v1/admin/users", params={"limit": 2, "sortBy": "name", "sortOrder": "asc"}
        )
    ).json()
    assert [user["name"] for user in body["data"]] == ["Admin", "Ann"]
    assert body["meta"]["totalPages"] == 2

    admins = (await client.get("/v1/admin/users", params={"role": "admin"})).json()["data"]
    assert [user["email"] for user in admins] == ["admin@example.com"]
    assert (
        await client.get("/v1/admin/users", params={"sortBy": "passwordHash"})
    ).status_code == 400


async def test_blocking_signs_out_and_unblocking_lets_back_in(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("admin@example.com", role=PlatformRole.ADMIN)
    await make_user("ann@example.com")
    await make_user("boss@example.com", role=PlatformRole.SUPER_ADMIN)
    await login(client, "admin@example.com")
    ids = await _ids(client)

    async with signed_in("ann@example.com") as ann:
        blocked = await client.put(
            f"/v1/admin/users/{ids['ann@example.com']}/status", json={"status": "blocked"}
        )
        assert blocked.json()["status"] == "blocked"
        # Signed out: their session can't be refreshed, and they can't sign in again
        assert (await ann.post("/v1/auth/refresh")).status_code == 401
    refused = await client.post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": "correct-horse-battery"}
    )
    assert refused.json().get("code") == "account_blocked"

    unblocked = await client.put(
        f"/v1/admin/users/{ids['ann@example.com']}/status", json={"status": "active"}
    )
    assert unblocked.json()["status"] == "active"

    # An admin can't block a super admin, or themselves
    for target in ("boss@example.com", "admin@example.com"):
        response = await client.put(
            f"/v1/admin/users/{ids[target]}/status", json={"status": "blocked"}
        )
        assert response.status_code in (403, 409), response.text


async def test_only_super_admins_change_roles_and_one_always_remains(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("boss@example.com", role=PlatformRole.SUPER_ADMIN, name="Boss")
    await make_user("ann@example.com")
    await make_user("admin@example.com", role=PlatformRole.ADMIN)
    await login(client, "boss@example.com")
    ids = await _ids(client)

    def role(email: str) -> str:
        return f"/v1/admin/users/{ids[email]}/role"

    # An admin can't change roles
    async with signed_in("admin@example.com") as admin:
        denied = await admin.put(role("ann@example.com"), json={"role": "admin"})
        assert denied.status_code == 403

    made: Any = (await client.put(role("ann@example.com"), json={"role": "admin"})).json()
    assert made["platformRole"] == "admin"

    # Not your own role; and the only super admin can't be demoted or blocked
    assert (await client.put(role("boss@example.com"), json={"role": "user"})).status_code == 409
    await client.put(role("ann@example.com"), json={"role": "super_admin"})
    async with signed_in("ann@example.com") as ann:
        # With a second super admin, the first can be demoted
        demoted = await ann.put(role("boss@example.com"), json={"role": "admin"})
        assert demoted.json()["platformRole"] == "admin"
        last = await ann.put(
            f"/v1/admin/users/{ids['ann@example.com']}/status", json={"status": "blocked"}
        )
        assert last.status_code == 409  # themselves


async def test_admins_resend_a_verification_email(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[Any]
) -> None:
    await make_user("admin@example.com", role=PlatformRole.ADMIN)
    await make_user("new@example.com", verified=False)
    await login(client, "admin@example.com")
    ids = await _ids(client)

    sent = await client.post(f"/v1/admin/users/{ids['new@example.com']}/resend-verification")
    assert sent.status_code == 204
    assert [email.to for email in outbox] == ["new@example.com"]
    already = await client.post(f"/v1/admin/users/{ids['admin@example.com']}/resend-verification")
    assert already.status_code == 409  # themselves (and verified)
