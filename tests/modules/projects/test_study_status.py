"""A study's status: ongoing, completed (read-only), re-opened. Needs Postgres."""

import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.studies.models import StudyMember, StudyStatusChange
from app.shared.enums import MemberRole, ProjectStatus
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree, signed_in

READ_ONLY = ["export", "share", "view"]
STUDY_LOCKED = "This study is completed: re-open it to make changes."


async def test_a_completed_study_is_read_only_until_reopened(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    study_a, study_b, ppk = tree["study_a"]["id"], tree["study_b"]["id"], tree["ppk"]["id"]
    assert tree["study_a"]["status"] == "ongoing"

    completed = await client.put(f"/v1/studies/{study_a}/status", json={"status": "completed"})
    assert completed.status_code == 200, completed.text
    assert (completed.json()["status"], completed.json()["permissions"]) == ("completed", READ_ONLY)

    # The study and its specifications can't change, and it says the study is why
    for change in [
        client.patch(f"/v1/studies/{study_a}", json={"title": "New"}),
        client.post(f"/v1/studies/{study_a}/specs", json={"datasetType": "PKPD"}),
        client.patch(f"/v1/specs/{ppk}", json={"customName": "x"}),
    ]:
        response = await change
        assert response.status_code == 409, response.text
        assert response.json()["message"] == STUDY_LOCKED
    spec = (await client.get(f"/v1/specs/{ppk}")).json()
    assert spec["permissions"] == READ_ONLY
    assert spec["study"]["status"] == "completed"  # pages inside can say so
    # The project and its other studies are unaffected
    assert (await client.patch(f"/v1/studies/{study_b}", json={"title": "Fine"})).status_code == 200

    reopened = await client.put(f"/v1/studies/{study_a}/status", json={"status": "reopened"})
    assert reopened.json()["status"] == "reopened"
    assert (await client.patch(f"/v1/specs/{ppk}", json={"customName": "x"})).status_code == 200

    history = (
        await db.scalars(
            select(StudyStatusChange)
            .where(StudyStatusChange.study_id == uuid.UUID(study_a))
            .order_by(StudyStatusChange.created_at)
        )
    ).all()
    assert [(h.from_status, h.to_status, h.changed_by_id) for h in history] == [
        (ProjectStatus.ONGOING, ProjectStatus.COMPLETED, ann.id),
        (ProjectStatus.COMPLETED, ProjectStatus.REOPENED, ann.id),
    ]


async def test_study_status_rules(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    ben = await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    project, study = tree["project"]["id"], tree["study_a"]["id"]
    status = f"/v1/studies/{study}/status"

    # In order: an ongoing study can only be completed
    assert (await client.put(status, json={"status": "reopened"})).status_code == 409

    # Not while the project is completed: everything in it is read-only
    await client.put(f"/v1/projects/{project}/status", json={"status": "completed"})
    locked = await client.put(status, json={"status": "completed"})
    assert locked.status_code == 409
    assert "project is completed" in locked.json()["message"]
    await client.put(f"/v1/projects/{project}/status", json={"status": "reopened"})

    # The study's owner only: an editor of the study can't
    db.add(
        StudyMember(
            study_id=uuid.UUID(study), user_id=ben.id, role=MemberRole.EDITOR, added_by_id=ann.id
        )
    )
    await db.commit()
    async with signed_in("ben@example.com") as other:
        assert (await other.put(status, json={"status": "completed"})).status_code == 403
    assert (await client.put(status, json={"status": "completed"})).status_code == 200
