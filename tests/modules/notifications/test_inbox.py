"""In-app notifications, email settings and digests. Needs Postgres."""

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.email import OutgoingEmail
from app.modules.notifications.inbox import send_due_digests
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree, signed_in
from tests.modules.reviews.test_reviews import team


async def test_review_requests_show_in_the_app_and_are_emailed(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: UserFactory,
    outbox: list[OutgoingEmail],
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    outbox.clear()
    await client.post(f"{url}/submit", json={"reviewerIds": [str(ids["rev"]), str(ids["ed"])]})
    assert sorted(e.to for e in outbox) == ["ed@example.com", "rev@example.com"]

    async with signed_in("rev@example.com") as rev:
        assert (await rev.get("/v1/notifications/unread-count")).json() == {"count": 1}
        listed = (await rev.get("/v1/notifications")).json()
        [item] = listed["items"]
        assert (item["kind"], item["actor"], listed["unreadCount"]) == (
            "review_requested",
            "Ann",
            1,
        )
        assert item["title"] == "Ann asked you to review SPEC-1001-PPK-v1"
        assert item["path"] == f"/specs/{spec['id']}/versions/1"
        assert (await rev.post(f"/v1/notifications/{item['id']}/read")).status_code == 204
        assert (await rev.get("/v1/notifications/unread-count")).json() == {"count": 0}
        # Filtered: read or unread
        read = (await rev.get("/v1/notifications", params={"show": "read"})).json()
        unread = (await rev.get("/v1/notifications", params={"show": "unread"})).json()
        assert ([i["id"] for i in read["items"]], unread["items"]) == ([item["id"]], [])
        assert (read["totalCount"], read["unreadCount"]) == (1, 0)
        # Deciding notifies the submitter
        await rev.post(f"{url}/decision", json={"decision": "approve"})

    # Only your own notifications
    async with signed_in("ed@example.com") as ed:
        response = await ed.post(f"/v1/notifications/{item['id']}/read")
        assert response.status_code == 404
        assert (await ed.post("/v1/notifications/read-all")).status_code == 204
        assert (await ed.get("/v1/notifications")).json()["unreadCount"] == 0
    [decided] = (await client.get("/v1/notifications")).json()["items"]
    assert decided["title"] == "Rev approved SPEC-1001-PPK-v1"


async def test_settings_and_digests(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: UserFactory,
    outbox: list[OutgoingEmail],
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    row_id = (await client.get(url)).json()["rows"][0]["id"]

    async with signed_in("rev@example.com") as rev:
        settings = (await rev.get("/v1/notifications/settings")).json()
        assert settings == {"mention": "digest", "digestHours": 24}
        assert (
            await rev.put("/v1/notifications/settings", json={**settings, "digestHours": 2})
        ).status_code == 422

    outbox.clear()
    # Review requests are always emailed straight away
    await client.post(f"{url}/submit", json={"reviewerIds": [str(ids["rev"])]})
    assert [e.template_name for e in outbox] == ["review_requested"]
    outbox.clear()
    for text in ("@Rev units?", "@Rev and EVID?"):
        await client.post(
            f"{url}/threads", json={"rowId": row_id, "body": text, "mentionIds": [str(ids["rev"])]}
        )
    assert outbox == []  # mentions wait for the digest

    async def send(email: OutgoingEmail) -> None:
        outbox.append(email)

    now = datetime.now(UTC)
    assert await send_due_digests(db, send, now) == 0  # not a day old yet
    assert await send_due_digests(db, send, now + timedelta(hours=25)) == 1
    [digest] = outbox
    assert (digest.to, digest.template_name, digest.context["count"]) == (
        "rev@example.com",
        "digest",
        2,
    )
    assert [item["body"] for item in digest.context["items"]] == ["@Rev units?", "@Rev and EVID?"]
    # Each notification is in one digest only
    assert await send_due_digests(db, send, now + timedelta(hours=50)) == 0

    # Read before the digest: not emailed
    await client.post(
        f"{url}/threads",
        json={"rowId": row_id, "body": "@Rev ok?", "mentionIds": [str(ids["rev"])]},
    )
    async with signed_in("rev@example.com") as rev:
        await rev.post("/v1/notifications/read-all")
    assert await send_due_digests(db, send, now + timedelta(hours=80)) == 0


async def test_invitations_to_people_with_an_account(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[OutgoingEmail]
) -> None:
    await make_user("ann@example.com", name="Ann")
    await make_user("ben@example.com", name="Ben")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    invitations = f"/v1/projects/{tree['project']['id']}/invitations"
    outbox.clear()
    for email in ("ben@example.com", "new@example.com"):
        await client.post(invitations, json={"email": email, "role": "viewer"})
    # Always emailed (the link accepts it); people with an account also see it in the app
    assert sorted(e.to for e in outbox) == ["ben@example.com", "new@example.com"]

    async with signed_in("ben@example.com") as ben:
        [notification] = (await ben.get("/v1/notifications")).json()["items"]
        assert notification["title"] == "Ann invited you to project BX-100 as viewer"
        [mine] = (await ben.get("/v1/invitations/mine")).json()
        assert (mine["label"], mine["role"], mine["invitedBy"]) == (
            "project BX-100",
            "viewer",
            "Ann",
        )
        accepted = (await ben.post(f"/v1/invitations/{mine['id']}/accept")).json()
        assert accepted["scopeId"] == tree["project"]["id"]
        assert (await ben.get("/v1/invitations/mine")).json() == []
        assert (await ben.get(f"/v1/projects/{tree['project']['id']}")).status_code == 200
