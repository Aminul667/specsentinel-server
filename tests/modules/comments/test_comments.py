"""Comment threads on a version's cells and rows. Needs Postgres."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.email import OutgoingEmail
from tests.conftest import UserFactory
from tests.modules.projects.test_projects import signed_in
from tests.modules.reviews.test_reviews import team


async def test_threads_replies_edits_and_resolving(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, _ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    version = (await client.get(url)).json()
    row_id = version["rows"][0]["id"]
    column_id = version["columns"][1]["id"]
    threads = f"{url}/threads"

    async with signed_in("rev@example.com") as rev:
        # On a cell, and on the whole row
        cell = await rev.post(
            threads, json={"rowId": row_id, "columnId": column_id, "body": " Check EVID "}
        )
        assert cell.status_code == 201, cell.text
        thread = cell.json()
        assert (thread["columnId"], thread["resolvedAt"]) == (column_id, None)
        assert [(c["author"]["name"], c["body"]) for c in thread["comments"]] == [
            ("Rev", "Check EVID")
        ]
        row = await rev.post(threads, json={"rowId": row_id, "body": "Is this row needed?"})
        assert row.json()["columnId"] is None
        # Only rows and columns the version has
        bad = await rev.post(threads, json={"rowId": "nope", "body": "?"})
        assert bad.status_code == 422
        assert (await rev.post(threads, json={"rowId": row_id, "body": "  "})).status_code == 422

    # Anyone who can comment replies and resolves; only the author edits
    thread_url = f"{threads}/{thread['id']}"
    reply = (await client.post(f"{thread_url}/comments", json={"body": "Fixed"})).json()
    first, answer = reply["comments"]
    assert answer["author"]["name"] == "Ann"
    response = await client.patch(f"{thread_url}/comments/{first['id']}", json={"body": "x"})
    assert response.status_code == 403
    async with signed_in("rev@example.com") as rev:
        edited = await rev.patch(
            f"{thread_url}/comments/{first['id']}", json={"body": "Check EVID for doses"}
        )
        assert edited.json()["comments"][0]["editedAt"] is not None
    resolved = (await client.post(f"{thread_url}/resolve")).json()
    assert resolved["resolvedBy"]["name"] == "Ann"
    # Resolved threads take no replies until reopened
    assert (await client.post(f"{thread_url}/comments", json={"body": "?"})).status_code == 409
    assert (await client.post(f"{thread_url}/reopen")).json()["resolvedAt"] is None

    # Viewers read them, but can't comment
    async with signed_in("vic@example.com") as vic:
        listed = (await vic.get(threads)).json()
        assert [len(t["comments"]) for t in listed] == [2, 1]
        assert (await vic.post(threads, json={"rowId": row_id, "body": "Hi"})).status_code == 403


async def test_request_changes_with_open_threads_and_approved_records(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    row_id = (await client.get(url)).json()["rows"][0]["id"]
    await client.post(f"{url}/submit", json={"reviewerIds": [str(ids["rev"])]})

    async with signed_in("rev@example.com") as rev:
        # Requesting changes needs a comment, or an open thread on the table
        request = {"decision": "request_changes"}
        assert (await rev.post(f"{url}/decision", json=request)).status_code == 422
        await rev.post(f"{url}/threads", json={"rowId": row_id, "body": "Wrong units"})
        response = await rev.post(f"{url}/decision", json=request)
        assert response.json()["status"] == "changes_requested"

    # Fixed, resolved, approved: the comments are a record from then on
    [thread] = (await client.get(f"{url}/threads")).json()
    await client.post(f"{url}/threads/{thread['id']}/resolve")
    await client.post(f"{url}/submit", json={"reviewerIds": [str(ids["rev"])]})
    async with signed_in("rev@example.com") as rev:
        await rev.post(f"{url}/decision", json={"decision": "approve"})
        version = (await rev.get(url)).json()
        assert "comment" not in version["permissions"]
        response = await rev.post(f"{url}/threads", json={"rowId": row_id, "body": "Late"})
        assert response.status_code == 409
        assert len((await rev.get(f"{url}/threads")).json()) == 1

    # A new version starts without comments
    await client.post(f"/v1/specs/{spec['id']}/versions/next", json={})
    assert (await client.get(f"/v1/specs/{spec['id']}/versions/2/threads")).json() == []


IMMEDIATE_MENTIONS = {
    "mention": "immediately",
    "reviewRequested": "immediately",
    "reviewDecided": "immediately",
    "digestHours": 24,
}


async def test_mentions_email_people_who_can_see_it(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: UserFactory,
    outbox: list[OutgoingEmail],
) -> None:
    spec, ids = await team(client, db, make_user)
    eve = await make_user("eve@example.com", name="Eve")  # no access
    url = f"/v1/specs/{spec['id']}/versions/1"
    row_id = (await client.get(url)).json()["rows"][0]["id"]

    people = (await client.get(f"/v1/specs/{spec['id']}/mentionable")).json()
    assert [p["name"] for p in people] == ["Ed", "Rev", "Vic"]  # not yourself, not Eve

    # Rev and Vic want mention emails straight away (the default is a daily digest)
    for who in ("rev", "vic"):
        async with signed_in(f"{who}@example.com") as person:
            saved = await person.put("/v1/notifications/settings", json={**IMMEDIATE_MENTIONS})
            assert saved.status_code == 200, saved.text
    outbox.clear()
    body = {"rowId": row_id, "body": "@Rev @Vic is this right?"}
    thread = (
        await client.post(
            f"{url}/threads",
            json={**body, "mentionIds": [str(ids["rev"]), str(ids["vic"]), str(ids["ann"])]},
        )
    ).json()
    [comment] = thread["comments"]
    assert [p["name"] for p in comment["mentions"]] == ["Rev", "Vic"]
    assert sorted(e.to for e in outbox) == ["rev@example.com", "vic@example.com"]
    assert outbox[0].template_name == "comment_mention"
    assert str(outbox[0].context["link"]).endswith(f"/versions/1?thread={thread['id']}")
    assert outbox[0].context["target"] == "row 1 (CL)"

    # Only people who can see the specification
    response = await client.post(f"{url}/threads", json={**body, "mentionIds": [str(eve.id)]})
    assert response.status_code == 422

    # Editing notifies only the people newly mentioned: Ed, whose emails wait for his digest
    outbox.clear()
    edited = await client.patch(
        f"{url}/threads/{thread['id']}/comments/{comment['id']}",
        json={"body": "@Rev @Ed is this right?", "mentionIds": [str(ids["rev"]), str(ids["ed"])]},
    )
    assert [p["name"] for p in edited.json()["comments"][0]["mentions"]] == ["Ed", "Rev"]
    assert outbox == []
    async with signed_in("ed@example.com") as ed:
        [notification] = (await ed.get("/v1/notifications")).json()["items"]
        assert notification["title"] == "Ann mentioned you on SPEC-1001-PPK-v1"
        assert notification["path"].endswith(f"?thread={thread['id']}")
