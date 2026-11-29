"""Projects, studies and specifications: creation, naming and access rules. Needs Postgres."""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.modules.projects.models import ProjectMember
from app.modules.specs import service as specs_service
from app.modules.studies import service as studies_service
from app.shared.enums import MemberRole
from tests.conftest import UserFactory, login


@asynccontextmanager
async def signed_in(email: str) -> AsyncGenerator[httpx.AsyncClient]:
    """A separate browser session for another user."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as other:
        await login(other, email)
        yield other


async def create_tree(client: httpx.AsyncClient) -> dict[str, Any]:
    """BX-100 with studies 1001 and 1002; 1001 has a PopPK and an ER specification."""
    project = (await client.post("/v1/projects", json={"code": "bx-100", "compound": "X7"})).json()
    study_a = (
        await client.post(f"/v1/projects/{project['id']}/studies", json={"number": "1001"})
    ).json()
    study_b = (
        await client.post(f"/v1/projects/{project['id']}/studies", json={"number": "1002"})
    ).json()
    ppk = (
        await client.post(f"/v1/studies/{study_a['id']}/specs", json={"name": "SPEC-1001-PPK"})
    ).json()
    er = (
        await client.post(f"/v1/studies/{study_a['id']}/specs", json={"name": "SPEC-1001-ER"})
    ).json()
    return {"project": project, "study_a": study_a, "study_b": study_b, "ppk": ppk, "er": er}


# --- Creating and naming -------------------------------------------------------------


async def test_create_project_study_and_spec(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")

    response = await client.post(
        "/v1/projects", json={"code": " bx-100 ", "title": "BX-100 program", "indication": ""}
    )
    assert response.status_code == 201
    project = response.json()
    assert project["code"] == "BX-100"  # trimmed, uppercased
    assert project["indication"] is None  # "" clears
    assert project["myRole"] == "owner"
    assert "delete" in project["permissions"]

    response = await client.post(
        f"/v1/projects/{project['id']}/studies", json={"number": "1001", "phase": "1"}
    )
    assert response.status_code == 201
    study = response.json()
    assert study["project"]["code"] == "BX-100"

    response = await client.post(
        f"/v1/studies/{study['id']}/specs",
        json={"name": "SPEC-1001-PPK", "startVersion": 1},
    )
    assert response.status_code == 201
    spec = response.json()
    assert (spec["identifier"], spec["startVersion"]) == ("SPEC-1001-PPK", 1)
    # No version until its basics are filled in; the first will be called this
    assert spec["versionLabel"] == "SPEC-1001-PPK-v1"
    assert spec["currentVersion"] is None
    assert spec["currentStatus"] is None
    assert spec["versions"] == []
    assert spec["newVersionBlocked"] is None

    # Counts and the dashboard list
    assert (await client.get(f"/v1/projects/{project['id']}")).json()["studyCount"] == 1
    assert (await client.get(f"/v1/studies/{study['id']}")).json()["specCount"] == 1
    recent = (await client.get("/v1/specs/recent")).json()
    assert [s["identifier"] for s in recent] == ["SPEC-1001-PPK"]


async def test_duplicates_are_rejected(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)

    response = await client.post("/v1/projects", json={"code": "BX-100"})
    assert response.status_code == 409
    assert response.json()["message"] == "You already have a project with the code BX-100."

    response = await client.post(
        f"/v1/projects/{tree['project']['id']}/studies", json={"number": "1001"}
    )
    assert response.status_code == 409

    response = await client.post(
        f"/v1/studies/{tree['study_a']['id']}/specs", json={"name": "SPEC-1001-PPK"}
    )
    assert response.status_code == 409
    assert response.json()["message"] == (
        "Study 1001 already has SPEC-1001-PPK-v1. Pick another name or version number."
    )


async def test_invalid_codes_are_rejected(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    for code in ["", "-BX", "BX 100", "x" * 41]:
        response = await client.post("/v1/projects", json={"code": code})
        assert response.status_code == 422, code


async def test_deleted_project_hides_everything(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)

    assert (await client.delete(f"/v1/projects/{tree['project']['id']}")).status_code == 204
    assert (await client.get(f"/v1/projects/{tree['project']['id']}")).status_code == 404
    assert (await client.get(f"/v1/specs/{tree['ppk']['id']}")).status_code == 404
    assert (await client.get("/v1/specs/recent")).json() == []
    # The code is free again
    assert (await client.post("/v1/projects", json={"code": "BX-100"})).status_code == 201


async def test_rename_spec(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)

    response = await client.patch(f"/v1/specs/{tree['ppk']['id']}", json={"name": "spec-1001"})
    assert response.json()["identifier"] == "spec-1001"
    assert response.json()["versionLabel"] == "spec-1001-v1"
    # Not to a name another specification's versions use, nor one with spaces
    taken = await client.patch(f"/v1/specs/{tree['ppk']['id']}", json={"name": "spec-1001"})
    assert taken.status_code == 200  # its own name is fine
    clash = await client.patch(f"/v1/specs/{tree['er']['id']}", json={"name": "SPEC-1001"})
    assert clash.status_code == 409
    bad = await client.patch(f"/v1/specs/{tree['er']['id']}", json={"name": "my spec"})
    assert bad.status_code == 422


# --- Access ---------------------------------------------------------------------------


async def test_outsiders_see_nothing(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)

    async with signed_in("ben@example.com") as ben:
        assert (await ben.get("/v1/projects")).json()["data"] == []
        for path in (
            f"/v1/projects/{tree['project']['id']}",
            f"/v1/studies/{tree['study_a']['id']}",
            f"/v1/specs/{tree['ppk']['id']}",
        ):
            assert (await ben.get(path)).status_code == 404, path  # 404, never 403
        assert (await ben.get("/v1/specs/recent")).json() == []


async def test_project_member_sees_everything(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    ben = await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    db.add(
        ProjectMember(
            project_id=uuid.UUID(tree["project"]["id"]),
            user_id=ben.id,
            role=MemberRole.VIEWER,
            added_by_id=ann.id,
        )
    )
    await db.commit()

    async with signed_in("ben@example.com") as other:
        project = (await other.get(f"/v1/projects/{tree['project']['id']}")).json()
        assert project["myRole"] == "viewer"
        assert project["studyCount"] == 2
        studies = (await other.get(f"/v1/projects/{tree['project']['id']}/studies")).json()
        assert [s["number"] for s in studies] == ["1001", "1002"]
        # A viewer can't change anything
        response = await other.post(
            f"/v1/projects/{tree['project']['id']}/studies", json={"number": "9"}
        )
        assert response.status_code == 403
        response = await other.patch(f"/v1/specs/{tree['ppk']['id']}", json={"name": "x"})
        assert response.status_code == 403


async def test_study_member_sees_that_study_only(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    ben = await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    await studies_service.add_member(
        db, uuid.UUID(tree["study_a"]["id"]), ben.id, MemberRole.EDITOR, ann.id
    )
    await db.commit()

    async with signed_in("ben@example.com") as other:
        projects = (await other.get("/v1/projects")).json()["data"]
        assert [p["code"] for p in projects] == ["BX-100"]
        assert projects[0]["myRole"] is None  # sees the project only to navigate
        assert projects[0]["studyCount"] == 1

        studies = (await other.get(f"/v1/projects/{tree['project']['id']}/studies")).json()
        assert [(s["number"], s["myRole"]) for s in studies] == [("1001", "editor")]
        assert (await other.get(f"/v1/studies/{tree['study_b']['id']}")).status_code == 404

        specs = (await other.get(f"/v1/studies/{tree['study_a']['id']}/specs")).json()
        assert sorted(s["identifier"] for s in specs) == ["SPEC-1001-ER", "SPEC-1001-PPK"]

        # Editor on the study: can add specifications there, but not studies to the project
        response = await other.post(
            f"/v1/studies/{tree['study_a']['id']}/specs", json={"name": "SPEC-1001-OTH"}
        )
        assert response.status_code == 201
        response = await other.post(
            f"/v1/projects/{tree['project']['id']}/studies", json={"number": "9"}
        )
        assert response.status_code == 403


async def test_spec_member_sees_that_spec_only(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    ben = await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    await specs_service.add_member(
        db, uuid.UUID(tree["ppk"]["id"]), ben.id, MemberRole.REVIEWER, ann.id
    )
    await db.commit()

    async with signed_in("ben@example.com") as other:
        spec = (await other.get(f"/v1/specs/{tree['ppk']['id']}")).json()
        assert spec["myRole"] == "reviewer"
        assert "review" in spec["permissions"]
        assert "edit" not in spec["permissions"]

        assert (await other.get(f"/v1/specs/{tree['er']['id']}")).status_code == 404
        study = (await other.get(f"/v1/studies/{tree['study_a']['id']}")).json()
        assert study["myRole"] is None
        assert study["specCount"] == 1
        specs = (await other.get(f"/v1/studies/{tree['study_a']['id']}/specs")).json()
        assert [s["identifier"] for s in specs] == ["SPEC-1001-PPK"]
        assert [s["identifier"] for s in (await other.get("/v1/specs/recent")).json()] == [
            "SPEC-1001-PPK"
        ]
