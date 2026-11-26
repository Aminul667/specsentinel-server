"""Shared limits count per client across every specification, not per URL. Needs Postgres."""

from collections.abc import Iterator

import httpx
import pytest

from app.core.rate_limit import limiter
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree


@pytest.fixture
def rate_limited() -> Iterator[None]:
    """Turn rate limiting on (tests run without it), with fresh in-memory counters."""
    limiter.reset()
    limiter.enabled = True
    yield
    limiter.enabled = False
    limiter.reset()


@pytest.mark.usefixtures("rate_limited")
async def test_invitations_are_limited_per_client_across_places(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    places = [
        f"/v1/projects/{tree['project']['id']}/invitations",
        f"/v1/studies/{tree['study_a']['id']}/invitations",
        f"/v1/specs/{tree['ppk']['id']}/invitations",
    ]
    # 30 an hour in all, whichever project, study or specification they're for
    for n in range(30):
        response = await client.post(
            places[n % len(places)], json={"email": f"p{n}@example.com", "role": "viewer"}
        )
        assert response.status_code == 201, (n, response.text)
    response = await client.post(
        f"/v1/studies/{tree['study_b']['id']}/invitations",
        json={"email": "one-more@example.com", "role": "viewer"},
    )
    assert response.status_code == 429
