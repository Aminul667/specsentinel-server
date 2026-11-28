"""Assignments and everyone's own workspace on approved versions. Needs Postgres."""

import asyncio
import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.email import OutgoingEmail
from tests.conftest import UserFactory
from tests.modules.projects.test_projects import signed_in
from tests.modules.projects.test_spec_versions import approve_latest
from tests.modules.reviews.test_reviews import team


async def approved_spec(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> tuple[dict[str, Any], dict[str, uuid.UUID], str, list[str]]:
    """The review team's spec with two rows (CL, V), v1 approved; its version URL and row ids."""
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    variable = (await client.get(url)).json()["columns"][0]["id"]
    await client.post(f"{url}/rows", json={"values": {variable: "V"}})
    await approve_latest(db, spec["id"], 1)
    rows = [row["id"] for row in (await client.get(url)).json()["rows"]]
    return spec, ids, url, rows


async def test_workspaces_are_private_and_only_on_approved_versions(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, _ids, url, rows = await approved_spec(client, db, make_user)

    # Ann marks both rows; Vic (a viewer) has a workspace of her own
    response = await client.patch(
        f"{url}/workspace/marks",
        json={"rowIds": rows, "status": "in_progress", "color": "sky", "note": "Check units"},
    )
    assert response.status_code == 200, response.text
    done = await client.patch(f"{url}/workspace/marks", json={"rowIds": rows[:1], "status": "done"})
    workspace = done.json()
    assert (workspace["counts"]["done"], workspace["counts"]["inProgress"]) == (1, 1)
    marks = {mark["rowId"]: mark for mark in workspace["marks"]}
    assert (marks[rows[0]]["color"], marks[rows[0]]["note"]) == ("sky", "Check units")

    async with signed_in("vic@example.com") as vic:
        mine = (await vic.get(f"{url}/workspace")).json()
        assert (mine["marks"], mine["counts"]["todo"], mine["counts"]["total"]) == ([], 2, 2)
        # A custom colour; a made-up one is refused
        custom = await vic.patch(
            f"{url}/workspace/marks", json={"rowIds": rows[:1], "color": "#7c3aed"}
        )
        assert custom.json()["marks"][0]["color"] == "#7c3aed"
        wrong = await vic.patch(f"{url}/workspace/marks", json={"rowIds": rows, "color": "red!"})
        assert wrong.status_code == 422
        # Back to nothing: To do with no colour and no note
        cleared = await vic.patch(
            f"{url}/workspace/marks", json={"rowIds": rows[:1], "color": None}
        )
        assert cleared.json()["marks"] == []
    # Ann's marks are untouched
    assert len((await client.get(f"{url}/workspace")).json()["marks"]) == 2

    # Rows of this version only; and only approved versions
    bad_row = await client.patch(f"{url}/workspace/marks", json={"rowIds": ["nope"], "note": "x"})
    assert bad_row.status_code == 422
    await client.post(f"/v1/specs/{spec['id']}/versions/next", json={})
    draft = await client.get(f"/v1/specs/{spec['id']}/versions/2/workspace")
    assert draft.status_code == 409


async def test_owner_assigns_programmers_and_sees_their_counts(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: UserFactory,
    outbox: list[OutgoingEmail],
) -> None:
    _spec, ids, url, rows = await approved_spec(client, db, make_user)
    stranger = await make_user("eve@example.com", name="Eve")
    outbox.clear()

    # Only owners assign, and only people who already have access (no invitations)
    async with signed_in("ed@example.com") as ed:
        response = await ed.put(f"{url}/assignments", json={"mainProgrammerIds": [str(ids["rev"])]})
        assert response.status_code == 403
    response = await client.put(f"{url}/assignments", json={"qcProgrammerIds": [str(stranger.id)]})
    assert response.status_code == 422

    assigned = await client.put(
        f"{url}/assignments",
        json={"mainProgrammerIds": [str(ids["rev"])], "qcProgrammerIds": [str(ids["vic"])]},
    )
    assert assigned.status_code == 200, assigned.text
    assert sorted((a["person"]["name"], a["role"]) for a in assigned.json()) == [
        ("Rev", "main_programmer"),
        ("Vic", "qc_programmer"),
    ]
    assert sorted((e.template_name, e.to) for e in outbox) == [
        ("assigned", "rev@example.com"),
        ("assigned", "vic@example.com"),
    ]
    assert str(outbox[0].context["link"]).endswith(f"{url.removeprefix('/v1')}/workspace")

    # Rev works; the owner sees counts only, others see who's assigned without them
    async with signed_in("rev@example.com") as rev:
        await rev.patch(f"{url}/workspace/marks", json={"rowIds": rows[:1], "status": "done"})
        [notification] = (await rev.get("/v1/notifications")).json()["items"]
        assert notification["title"] == "Ann assigned you as main programmer on SPEC-1001-PPK-v1"
        assert all(a["counts"] is None for a in (await rev.get(f"{url}/assignments")).json())
    listed = {
        a["person"]["name"]: a["counts"] for a in (await client.get(f"{url}/assignments")).json()
    }
    assert (listed["Rev"]["done"], listed["Rev"]["total"], listed["Vic"]["done"]) == (1, 2, 0)

    # Replacing the list: nobody new, nobody emailed
    outbox.clear()
    kept = await client.put(f"{url}/assignments", json={"mainProgrammerIds": [str(ids["rev"])]})
    assert [a["person"]["name"] for a in kept.json()] == ["Rev"]
    assert outbox == []


async def test_marks_carry_over_to_the_next_approved_version(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, _ids, url, rows = await approved_spec(client, db, make_user)
    await client.patch(f"{url}/workspace/marks", json={"rowIds": rows, "status": "done"})
    await client.patch(f"{url}/workspace/marks", json={"rowIds": rows[1:], "color": "plum"})
    await client.post(
        f"{url}/workspace/groups", json={"name": "Covariates", "color": "teal", "rowIds": rows[1:]}
    )

    # v2 changes the second row, then is approved
    versions = f"/v1/specs/{spec['id']}/versions"
    v2 = (await client.post(f"{versions}/next", json={})).json()
    variable = v2["columns"][0]["id"]
    await client.patch(f"{versions}/2/rows/{rows[1]}", json={"values": {variable: "VSS"}})
    await approve_latest(db, spec["id"], 2)

    workspace = (await client.get(f"{versions}/2/workspace")).json()
    assert workspace["copiedFrom"] == 1
    marks = {mark["rowId"]: (mark["status"], mark["color"]) for mark in workspace["marks"]}
    # Unchanged: still done; changed: back to To do, its colour kept
    assert marks == {rows[0]: ("done", None), rows[1]: ("todo", "plum")}
    # Groups come along, with their rows
    [group] = workspace["groups"]
    assert (group["name"], group["color"]) == ("Covariates", "teal")
    grouped = {mark["rowId"]: mark["groupId"] for mark in workspace["marks"]}
    assert grouped == {rows[0]: None, rows[1]: group["id"]}
    # Copied once only
    await client.delete(f"{versions}/2/workspace/groups/{group['id']}")
    await client.patch(
        f"{versions}/2/workspace/marks", json={"rowIds": rows, "color": None, "status": "todo"}
    )
    assert (await client.get(f"{versions}/2/workspace")).json()["marks"] == []


async def test_groups_in_your_own_workspace(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    _spec, _ids, url, rows = await approved_spec(client, db, make_user)
    groups = f"{url}/workspace/groups"

    # A group with both rows; a row is in one group at most, so a second group takes one over
    first = await client.post(groups, json={"name": " Dosing ", "color": "sky", "rowIds": rows})
    assert first.status_code == 201, first.text
    [dosing] = first.json()["groups"]
    assert dosing["name"] == "Dosing"
    second = (
        await client.post(groups, json={"name": "Time", "color": "#7c3aed", "rowIds": rows[1:]})
    ).json()
    time = second["groups"][1]
    assert {m["rowId"]: m["groupId"] for m in second["marks"]} == {
        rows[0]: dosing["id"],
        rows[1]: time["id"],
    }
    # Grouping alone keeps rows To do
    assert second["counts"]["todo"] == 2

    # Names are unique in a workspace; rename and recolour
    taken = await client.post(groups, json={"name": "Dosing", "color": "pink"})
    assert taken.status_code == 409
    renamed = await client.patch(
        f"{groups}/{time['id']}", json={"name": "Times", "color": "maroon"}
    )
    assert (renamed.json()["groups"][1]["name"], renamed.json()["groups"][1]["color"]) == (
        "Times",
        "maroon",
    )
    clash = await client.patch(f"{groups}/{time['id']}", json={"name": "Dosing"})
    assert clash.status_code == 409

    # Moving a row and taking it out of its group, through the marks
    moved = await client.patch(
        f"{url}/workspace/marks", json={"rowIds": rows[1:], "groupId": dosing["id"]}
    )
    assert {m["groupId"] for m in moved.json()["marks"]} == {dosing["id"]}
    out = await client.patch(f"{url}/workspace/marks", json={"rowIds": rows[:1], "groupId": None})
    assert [m["rowId"] for m in out.json()["marks"]] == rows[1:]

    # Deleting a group keeps its rows' marks, ungrouped
    await client.patch(f"{url}/workspace/marks", json={"rowIds": rows[1:], "status": "done"})
    deleted = (await client.delete(f"{groups}/{dosing['id']}")).json()
    assert [g["name"] for g in deleted["groups"]] == ["Times"]
    assert [(m["status"], m["groupId"]) for m in deleted["marks"]] == [("done", None)]

    # Only your own groups
    async with signed_in("vic@example.com") as vic:
        assert (await vic.get(f"{url}/workspace")).json()["groups"] == []
        theirs = await vic.patch(f"{groups}/{time['id']}", json={"name": "Mine"})
        assert theirs.status_code == 404
        wrong = await vic.patch(
            f"{url}/workspace/marks", json={"rowIds": rows, "groupId": time["id"]}
        )
        assert wrong.status_code == 404


async def test_opening_a_workspace_twice_at_once(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    """The first open is recorded once, even when two requests arrive together."""
    _spec, _ids, url, _rows = await approved_spec(client, db, make_user)
    first, second = await asyncio.gather(
        client.get(f"{url}/workspace"), client.get(f"{url}/workspace")
    )
    assert (first.status_code, second.status_code) == (200, 200), (first.text, second.text)
