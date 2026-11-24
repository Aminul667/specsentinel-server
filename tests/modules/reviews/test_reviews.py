"""Submitting a version for review, deciding and withdrawing. Needs Postgres."""

import uuid
from io import BytesIO
from typing import Any

import httpx
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.email import OutgoingEmail
from app.modules.specs import service as specs_service
from app.shared.enums import MemberRole
from tests.conftest import UserFactory, login
from tests.modules.exports.test_exports import make_version
from tests.modules.projects.test_projects import create_tree, signed_in
from tests.modules.projects.test_spec_versions import OUTPUT
from tests.modules.sharing.test_sharing import invitation_token


async def team(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> tuple[dict[str, Any], dict[str, uuid.UUID]]:
    """Ann (owner) with a finished v1, and Ed (editor), Rev (reviewer), Vic (viewer) on it."""
    ann = await make_user("ann@example.com", name="Ann")
    ids = {"ann": ann.id}
    await login(client, "ann@example.com")
    spec, _ = await make_version(client)
    for name, role in (
        ("ed", MemberRole.EDITOR),
        ("rev", MemberRole.REVIEWER),
        ("vic", MemberRole.VIEWER),
    ):
        user = await make_user(f"{name}@example.com", name=name.title())
        ids[name] = user.id
        await specs_service.add_member(db, uuid.UUID(spec["id"]), user.id, role, ann.id)
    await db.commit()
    return spec, ids


async def test_submit_request_changes_resubmit_approve(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: UserFactory,
    outbox: list[OutgoingEmail],
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"

    # Anyone with review permission on the specification, except yourself
    candidates = (await client.get(f"/v1/specs/{spec['id']}/reviewers")).json()
    assert [(c["name"], c["role"]) for c in candidates] == [("Ed", "editor"), ("Rev", "reviewer")]

    response = await client.post(
        f"{url}/submit", json={"reviewerIds": [str(ids["rev"])], "changeNote": "First version"}
    )
    assert response.status_code == 200, response.text
    version = response.json()
    assert version["status"] == "in_review"
    assert "edit" not in version["permissions"]  # read-only while in review
    [review] = version["reviews"]
    assert (review["changeNote"], review["outcome"]) == ("First version", None)
    assert [r["name"] for r in review["reviewers"]] == ["Rev"]
    assert review["submittedBy"]["name"] == "Ann"
    [email] = outbox
    assert (email.template_name, email.to) == ("review_requested", "rev@example.com")
    assert (await client.put(f"{url}/texts", json={"textBefore": ""})).status_code == 409

    # Only the picked reviewers decide: not the submitter, not other editors
    approve = {"decision": "approve"}
    assert (await client.post(f"{url}/decision", json=approve)).status_code == 403
    async with signed_in("ed@example.com") as ed:
        assert (await ed.post(f"{url}/decision", json=approve)).status_code == 403

    async with signed_in("rev@example.com") as rev:
        # Requesting changes says what to change
        response = await rev.post(f"{url}/decision", json={"decision": "request_changes"})
        assert response.status_code == 422
        response = await rev.post(
            f"{url}/decision",
            json={"decision": "request_changes", "comment": "EVID is wrong for doses"},
        )
        assert response.json()["status"] == "changes_requested"
    assert (outbox[-1].template_name, outbox[-1].to) == ("review_decided", "ann@example.com")
    assert outbox[-1].context["approved"] is False

    # The same version is editable again, then goes back for review
    version = (await client.get(url)).json()
    assert "edit" in version["permissions"]
    assert (await client.put(f"{url}/texts", json={"textBefore": ""})).status_code == 200
    reviewers = [str(ids["rev"]), str(ids["ed"])]
    response = await client.post(
        f"{url}/submit", json={"reviewerIds": reviewers, "changeNote": "Fixed EVID"}
    )
    assert response.json()["status"] == "in_review"

    async with signed_in("ed@example.com") as ed:
        response = await ed.post(f"{url}/decision", json={**approve, "comment": "Good"})
        assert response.json()["status"] == "approved"
    # The first decision settles it
    async with signed_in("rev@example.com") as rev:
        assert (await rev.post(f"{url}/decision", json=approve)).status_code == 409

    version = (await client.get(url)).json()
    assert [(r["outcome"], r["changeNote"]) for r in version["reviews"]] == [
        ("changes_requested", "First version"),
        ("approved", "Fixed EVID"),
    ]
    assert version["reviews"][1]["decidedBy"]["name"] == "Ed"
    detail = (await client.get(f"/v1/specs/{spec['id']}")).json()
    assert (detail["currentStatus"], detail["newVersionBlocked"]) == ("approved", None)
    assert detail["versions"][0]["changeNote"] == "Fixed EVID"
    # Approved for good
    assert (await client.post(f"{url}/submit", json={"reviewerIds": reviewers})).status_code == 409


async def test_who_can_be_picked(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1/submit"
    for who in ("ann", "vic"):  # yourself, or someone who can't review
        response = await client.post(url, json={"reviewerIds": [str(ids[who])]})
        assert response.status_code == 422, who
    assert (await client.post(url, json={"reviewerIds": []})).status_code == 422
    # Reviewers and viewers can't submit
    async with signed_in("rev@example.com") as rev:
        assert (await rev.get(f"/v1/specs/{spec['id']}/reviewers")).status_code == 403


async def test_unfinished_versions_cant_be_submitted(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    reviewer = await make_user("rev@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    spec = tree["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    await client.post(
        f"/v1/projects/{tree['project']['id']}/invitations",
        json={"email": "rev@example.com", "role": "reviewer"},
    )
    response = await client.post(
        f"/v1/specs/{spec['id']}/versions/1/submit", json={"reviewerIds": [str(reviewer.id)]}
    )
    assert response.status_code == 409
    assert "Finish setting up" in response.json()["message"]


async def test_withdraw(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    await client.post(f"{url}/submit", json={"reviewerIds": [str(ids["rev"])]})

    async with signed_in("ed@example.com") as ed:
        # Not the submitter, not an owner
        assert (await ed.post(f"{url}/withdraw")).status_code == 403
    version = (await client.post(f"{url}/withdraw")).json()
    assert version["status"] == "draft"
    assert version["reviews"][0]["outcome"] == "withdrawn"
    assert (await client.post(f"{url}/withdraw")).status_code == 409  # nothing in review


async def test_exports_name_the_approver(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    await client.post(f"{url}/submit", json={"reviewerIds": [str(ids["rev"])]})
    async with signed_in("rev@example.com") as rev:
        await rev.post(f"{url}/decision", json={"decision": "approve"})
    book = load_workbook(BytesIO((await client.get(f"{url}/export?format=xlsx")).content))
    details = {row[0]: row[1] for row in book["Specification"].iter_rows(values_only=True)}
    assert str(details["Approved"]).endswith("by Rev")
    assert "DRAFT: not approved" not in details  # no marker once approved


async def test_invite_reviewers_by_email(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: UserFactory,
    outbox: list[OutgoingEmail],
) -> None:
    spec, _ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    # A new address, a viewer (the owner makes them a reviewer) and someone who already can
    emails = ["New@example.com", "vic@example.com", "rev@example.com"]
    response = await client.post(
        f"{url}/submit", json={"inviteEmails": emails, "changeNote": "First version"}
    )
    assert response.status_code == 200, response.text
    [review] = response.json()["reviews"]
    assert [r["name"] for r in review["reviewers"]] == ["Rev", "Vic"]
    assert review["invited"] == ["new@example.com"]
    sent = sorted((email.template_name, email.to) for email in outbox)
    assert sent == [
        ("review_invitation", "new@example.com"),
        ("review_requested", "rev@example.com"),
        ("review_requested", "vic@example.com"),
    ]
    token = invitation_token(next(e for e in outbox if e.template_name == "review_invitation"))

    # Accepting makes them a reviewer of the specification and of the open review
    await make_user("new@example.com", name="Nia")
    async with signed_in("new@example.com") as nia:
        accepted = (await nia.post(f"/v1/invitations/token/{token}/accept")).json()
        assert accepted["path"] == f"/specs/{spec['id']}/versions/1"
        version = (await nia.get(url)).json()
        assert "review" in version["permissions"]
        [review] = version["reviews"]
        assert [r["name"] for r in review["reviewers"]] == ["Nia", "Rev", "Vic"]
        assert review["invited"] == []
        response = await nia.post(f"{url}/decision", json={"decision": "approve"})
        assert response.json()["status"] == "approved"


async def test_who_can_be_invited_to_review(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, _ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1/submit"
    async with signed_in("ed@example.com") as ed:
        # Not yourself; and an editor can't make a viewer a reviewer
        for email in ("ed@example.com", "vic@example.com"):
            response = await ed.post(url, json={"inviteEmails": [email]})
            assert response.status_code == 422, email
        assert "Ask an owner" in response.json()["message"]
        # But an editor can invite someone new as a reviewer of this specification
        response = await ed.post(url, json={"inviteEmails": ["new@example.com"]})
        assert response.json()["reviews"][0]["invited"] == ["new@example.com"]
    members = (await client.get(f"/v1/specs/{spec['id']}/members")).json()
    assert [(i["email"], i["role"]) for i in members["invitations"]] == [
        ("new@example.com", "reviewer")
    ]


async def test_waiting_for_my_review(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    spec, ids = await team(client, db, make_user)
    url = f"/v1/specs/{spec['id']}/versions/1"
    await client.post(
        f"{url}/submit", json={"reviewerIds": [str(ids["rev"])], "changeNote": "First version"}
    )
    # Not the submitter's to review, nor anyone who wasn't picked
    assert (await client.get("/v1/reviews/waiting")).json() == []
    async with signed_in("ed@example.com") as ed:
        assert (await ed.get("/v1/reviews/waiting")).json() == []

    async with signed_in("rev@example.com") as rev:
        row_id = (await rev.get(url)).json()["rows"][0]["id"]
        await rev.post(f"{url}/threads", json={"rowId": row_id, "body": "Units?"})
        [waiting] = (await rev.get("/v1/reviews/waiting")).json()
        assert (waiting["label"], waiting["versionNumber"]) == ("SPEC-1001-PPK-v1", 1)
        assert (waiting["submittedBy"]["name"], waiting["changeNote"]) == ("Ann", "First version")
        assert waiting["openThreads"] == 1
        assert waiting["spec"]["id"] == spec["id"]
        # Decided: off the list
        await rev.post(f"{url}/decision", json={"decision": "approve"})
        assert (await rev.get("/v1/reviews/waiting")).json() == []
