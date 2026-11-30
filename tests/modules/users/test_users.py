"""Your own account. Needs Postgres (the admin area: tests/modules/admin)."""

import httpx

from tests.conftest import UserFactory, login


async def test_update_my_name(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")

    response = await client.patch("/v1/users/me", json={"name": "  Ann Renamed  "})
    assert response.status_code == 200
    assert response.json()["name"] == "Ann Renamed"
