"""Specification names and version numbers: spec-1001 from v3 makes spec-1001-v3, v4…
Version names are unique in the study. Needs Postgres."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import UserFactory, login
from tests.modules.projects.test_spec_versions import OUTPUT, approve_latest


async def _study(client: httpx.AsyncClient) -> str:
    project = (await client.post("/v1/projects", json={"code": "bx-100"})).json()
    study = await client.post(f"/v1/projects/{project['id']}/studies", json={"number": "1001"})
    return study.json()["id"]


async def test_versions_count_up_from_the_first_number(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    study = await _study(client)

    created = await client.post(
        f"/v1/studies/{study}/specs", json={"name": "spec-1001", "startVersion": 3}
    )
    assert created.status_code == 201, created.text
    spec = created.json()
    assert (spec["identifier"], spec["versionLabel"]) == ("spec-1001", "spec-1001-v3")

    first = await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    assert (first.json()["number"], first.json()["label"]) == (3, "spec-1001-v3")
    await approve_latest(db, spec["id"], 3)
    second = await client.post(f"/v1/specs/{spec['id']}/versions/next", json={})
    assert (second.json()["number"], second.json()["label"]) == (4, "spec-1001-v4")

    # The study's list has each specification with every version, newest first
    [listed] = (await client.get(f"/v1/studies/{study}/specs")).json()
    assert [v["label"] for v in listed["versions"]] == ["spec-1001-v4", "spec-1001-v3"]

    # Deleting v4 (a draft) leaves v3; v3 is approved, so it stays
    assert (await client.delete(f"/v1/specs/{spec['id']}/versions/4")).status_code == 204
    assert (await client.get(f"/v1/specs/{spec['id']}")).json()["currentVersion"] == 3


async def test_version_names_are_unique_in_the_study(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    study = await _study(client)
    url = f"/v1/studies/{study}/specs"

    later = (await client.post(url, json={"name": "spec-1001", "startVersion": 3})).json()
    await client.post(f"/v1/specs/{later['id']}/versions", json=OUTPUT)

    # The same name is fine while the version names differ (case doesn't matter)
    early = await client.post(url, json={"name": "SPEC-1001", "startVersion": 1})
    assert early.status_code == 201, early.text
    early_id = early.json()["id"]
    # ...but not one that names a version already there
    taken = await client.post(url, json={"name": "spec-1001", "startVersion": 3})
    assert taken.status_code == 409
    assert "spec-1001-v3" in taken.json()["message"]

    # Counting up into a name already used is refused too: v1, v2, then v3 is taken
    await client.post(f"/v1/specs/{early_id}/versions", json=OUTPUT)
    await approve_latest(db, early_id, 1)
    assert (await client.post(f"/v1/specs/{early_id}/versions/next", json={})).status_code == 201
    await approve_latest(db, early_id, 2)
    blocked = await client.post(f"/v1/specs/{early_id}/versions/next", json={})
    assert blocked.status_code == 409

    # Names: letters, digits, dots, dashes and underscores; version numbers from 1
    for wrong in [{"name": "my spec"}, {"name": ""}, {"name": "spec-2", "startVersion": 0}]:
        assert (await client.post(url, json=wrong)).status_code == 422
