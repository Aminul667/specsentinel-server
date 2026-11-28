"""A project's status: ongoing, completed (read-only), re-opened. Needs Postgres."""

import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.projects.models import ProjectMember, ProjectStatusChange
from app.shared.enums import MemberRole, ProjectStatus
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree, signed_in

READ_ONLY = ["export", "share", "view"]


async def test_new_projects_are_ongoing(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    assert tree["project"]["status"] == "ongoing"
    assert tree["study_a"]["project"]["status"] == "ongoing"  # shown inside it too


async def test_a_completed_project_is_read_only_until_reopened(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    project_id, study_id, ppk_id = tree["project"]["id"], tree["study_a"]["id"], tree["ppk"]["id"]
    status = f"/v1/projects/{project_id}/status"

    completed = await client.put(status, json={"status": "completed"})
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"
    assert completed.json()["permissions"] == READ_ONLY

    # Nothing in it can change, even for its owner, and it says why
    changes = [
        client.patch(f"/v1/projects/{project_id}", json={"title": "New"}),
        client.post(f"/v1/projects/{project_id}/studies", json={"number": "9"}),
        client.patch(f"/v1/studies/{study_id}", json={"title": "New"}),
        client.post(f"/v1/studies/{study_id}/specs", json={"datasetType": "PKPD"}),
        client.patch(f"/v1/specs/{ppk_id}", json={"customName": "x"}),
        client.delete(f"/v1/projects/{project_id}"),
    ]
    for change in changes:
        response = await change
        assert response.status_code == 409, response.text
        assert (
            response.json()["message"] == "This project is completed: re-open it to make changes."
        )
    # Reading still works, everywhere inside it
    assert (await client.get(f"/v1/studies/{study_id}")).json()["permissions"] == READ_ONLY
    assert (await client.get(f"/v1/specs/{ppk_id}")).json()["permissions"] == READ_ONLY

    # Re-opened: everything can change again
    reopened = await client.put(status, json={"status": "reopened"})
    assert reopened.json()["status"] == "reopened"
    assert "edit" in reopened.json()["permissions"]
    assert (
        await client.patch(f"/v1/projects/{project_id}", json={"title": "New"})
    ).status_code == 200

    # Each change is recorded
    history = (
        await db.scalars(
            select(ProjectStatusChange)
            .where(ProjectStatusChange.project_id == uuid.UUID(project_id))
            .order_by(ProjectStatusChange.created_at)
        )
    ).all()
    assert [(h.from_status, h.to_status, h.changed_by_id) for h in history] == [
        (ProjectStatus.ONGOING, ProjectStatus.COMPLETED, ann.id),
        (ProjectStatus.COMPLETED, ProjectStatus.REOPENED, ann.id),
    ]


async def test_status_changes_in_order_and_by_the_owner_only(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    ben = await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    project_id = tree["project"]["id"]
    status = f"/v1/projects/{project_id}/status"

    # An ongoing project can only be completed; it can't be "re-opened"
    assert (await client.put(status, json={"status": "reopened"})).status_code == 409
    assert (await client.put(status, json={"status": "ongoing"})).status_code == 409
    await client.put(status, json={"status": "completed"})
    # Completed: only re-opened; re-opened: only completed (never plain ongoing again)
    assert (await client.put(status, json={"status": "completed"})).status_code == 409
    await client.put(status, json={"status": "reopened"})
    assert (await client.put(status, json={"status": "ongoing"})).status_code == 409
    assert (await client.put(status, json={"status": "completed"})).status_code == 200

    # An editor can't change it
    db.add(
        ProjectMember(
            project_id=uuid.UUID(project_id),
            user_id=ben.id,
            role=MemberRole.EDITOR,
            added_by_id=ann.id,
        )
    )
    await db.commit()
    async with signed_in("ben@example.com") as other:
        assert (await other.put(status, json={"status": "reopened"})).status_code == 403


async def test_projects_are_filtered_by_status(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    done = (await client.post("/v1/projects", json={"code": "bx-100"})).json()
    await client.post("/v1/projects", json={"code": "bx-200"})
    await client.put(f"/v1/projects/{done['id']}/status", json={"status": "completed"})

    def codes(response: httpx.Response) -> list[str]:
        return [project["code"] for project in response.json()["data"]]

    assert codes(await client.get("/v1/projects", params={"status": "completed"})) == ["BX-100"]
    assert codes(await client.get("/v1/projects", params={"status": "ongoing"})) == ["BX-200"]
    assert sorted(codes(await client.get("/v1/projects"))) == ["BX-100", "BX-200"]
