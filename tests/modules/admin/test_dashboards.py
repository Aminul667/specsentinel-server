"""The dashboards' numbers: your own (any user) and the platform's (admins). Needs Postgres."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.enums import PlatformRole
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree, signed_in
from tests.modules.projects.test_spec_versions import OUTPUT, approve_latest


async def test_your_summary_counts_only_what_you_can_see(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    await make_user("ann@example.com")
    await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    ppk = tree["ppk"]["id"]
    await client.post(f"/v1/specs/{ppk}/versions", json=OUTPUT)
    await approve_latest(db, ppk, 1)

    summary = (await client.get("/v1/dashboard/summary")).json()
    assert summary["projects"] == 1
    assert summary["specifications"] == {
        "notStarted": 1,  # the ER specification has no version yet
        "draft": 0,
        "inReview": 0,
        "changesRequested": 0,
        "approved": 1,
    }
    assert (summary["reviewsWaiting"], summary["openMentions"], summary["programming"]) == (0, 0, 0)

    # Someone else sees none of Ann's work
    async with signed_in("ben@example.com") as ben:
        theirs = (await ben.get("/v1/dashboard/summary")).json()
        assert theirs["projects"] == 0
        assert sum(theirs["specifications"].values()) == 0


async def test_platform_stats_are_counts_for_admins_only(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("admin@example.com", role=PlatformRole.ADMIN)
    await make_user("ann@example.com")
    await make_user("new@example.com", verified=False)
    async with signed_in("ann@example.com") as ann:
        assert (await ann.get("/v1/admin/stats")).status_code == 403
        await create_tree(ann)

    await login(client, "admin@example.com")
    stats = (await client.get("/v1/admin/stats")).json()
    users = stats["users"]
    assert (users["total"], users["newLast7Days"], users["unverified"], users["admins"]) == (
        3,
        3,
        1,
        1,
    )
    assert users["blocked"] == 0
    content = stats["content"]
    assert (content["projects"], content["studies"], content["specifications"]) == (1, 2, 2)
    assert content["versions"] == 0
    # 30 days, oldest first, today's sign-ups on the last
    assert len(stats["signups"]) == 30
    assert stats["signups"][-1]["count"] == 3
    assert sum(day["count"] for day in stats["signups"]) == 3
