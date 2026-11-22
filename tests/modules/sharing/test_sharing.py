"""Invitations and who has access. Needs Postgres."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.notifications.email import OutgoingEmail
from app.modules.sharing.models import Invitation
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree, signed_in


def invitation_token(email: OutgoingEmail) -> str:
    return str(email.context["link"]).rsplit("/", 1)[-1]


async def test_invite_accept_and_manage_access(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[OutgoingEmail]
) -> None:
    await make_user("ann@example.com", name="Ann Owner")
    await make_user("ben@example.com", name="Ben Reviewer")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    url = f"/v1/specs/{spec['id']}"

    response = await client.post(
        f"{url}/invitations", json={"email": " Ben@Example.com ", "role": "reviewer"}
    )
    assert response.status_code == 201, response.text
    assert response.json()["email"] == "ben@example.com"
    [email] = outbox
    assert email.template_name == "invitation"
    assert email.to == "ben@example.com"
    assert email.context["place"] == "SPEC-1001-PPK"
    token = invitation_token(email)

    # Anyone with the link can see what it's for
    preview = (await client.get(f"/v1/invitations/token/{token}")).json()
    assert (preview["label"], preview["role"], preview["status"]) == (
        "SPEC-1001-PPK",
        "reviewer",
        "pending",
    )
    assert preview["invitedBy"] == "Ann Owner"

    # Owners see the open invitation
    info = (await client.get(f"{url}/members")).json()
    assert info["canShare"] is True
    assert [i["email"] for i in info["invitations"]] == ["ben@example.com"]

    async with signed_in("ben@example.com") as ben:
        assert (await ben.get(url)).status_code == 404  # no access yet
        accepted = (await ben.post(f"/v1/invitations/token/{token}/accept")).json()
        assert accepted["label"] == "SPEC-1001-PPK"
        spec_for_ben = (await ben.get(url)).json()
        assert spec_for_ben["myRole"] == "reviewer"
        # Used once only
        assert (await ben.post(f"/v1/invitations/token/{token}/accept")).status_code == 409
        # Members can see who has access, but not the invitations
        info = (await ben.get(f"{url}/members")).json()
        assert info["canShare"] is False
        assert info["invitations"] == []
        # ...and can't share
        assert (
            await ben.post(
                f"{url}/invitations", json={"email": "cat@example.com", "role": "viewer"}
            )
        ).status_code == 403

    info = (await client.get(f"{url}/members")).json()
    ben_id = next(m["userId"] for m in info["members"] if m["email"] == "ben@example.com")
    assert info["invitations"] == []
    # Inviting someone who already has access
    response = await client.post(
        f"{url}/invitations", json={"email": "ben@example.com", "role": "editor"}
    )
    assert response.status_code == 409

    # Change Ben's role, then remove him
    info = (await client.patch(f"{url}/members/{ben_id}", json={"role": "editor"})).json()
    assert next(m["role"] for m in info["members"] if m["userId"] == ben_id) == "editor"
    assert (await client.delete(f"{url}/members/{ben_id}")).status_code == 204
    async with signed_in("ben@example.com") as ben:
        assert (await ben.get(url)).status_code == 404


async def test_only_the_invited_verified_address_can_accept(
    client: httpx.AsyncClient,
    make_user: UserFactory,
    outbox: list[OutgoingEmail],
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unverified accounts can sign in when verification isn't required (as in development);
    # accepting an invitation still needs a verified email
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", False)
    await make_user("ann@example.com")
    await make_user("ben@example.com")
    await make_user("eve@example.com")
    await make_user("unverified@example.com", verified=False)
    await login(client, "ann@example.com")
    project = (await create_tree(client))["project"]
    url = f"/v1/projects/{project['id']}"

    await client.post(f"{url}/invitations", json={"email": "ben@example.com", "role": "editor"})
    token = invitation_token(outbox[-1])
    async with signed_in("eve@example.com") as eve:
        response = await eve.post(f"/v1/invitations/token/{token}/accept")
        assert response.status_code == 403
        assert response.json()["code"] == "invitation_other_email"

    await client.post(
        f"{url}/invitations", json={"email": "unverified@example.com", "role": "viewer"}
    )
    unverified_token = invitation_token(outbox[-1])
    async with signed_in("unverified@example.com") as unverified:
        response = await unverified.post(f"/v1/invitations/token/{unverified_token}/accept")
        assert response.status_code == 403
        assert response.json()["code"] == "email_not_verified"

    # After 72 hours it no longer works
    await db.execute(
        update(Invitation)
        .where(Invitation.email == "ben@example.com")
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db.commit()
    assert (await client.get(f"/v1/invitations/token/{token}")).json()["status"] == "expired"
    async with signed_in("ben@example.com") as ben:
        assert (await ben.post(f"/v1/invitations/token/{token}/accept")).status_code == 409


async def test_inviting_again_renews_and_cancelling_stops_the_link(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[OutgoingEmail]
) -> None:
    await make_user("ann@example.com")
    await make_user("ben@example.com")
    await login(client, "ann@example.com")
    study = (await create_tree(client))["study_a"]
    url = f"/v1/studies/{study['id']}"

    first = (
        await client.post(f"{url}/invitations", json={"email": "ben@example.com", "role": "viewer"})
    ).json()
    old_token = invitation_token(outbox[-1])
    again = (
        await client.post(f"{url}/invitations", json={"email": "ben@example.com", "role": "editor"})
    ).json()
    assert again["id"] == first["id"]  # the same invitation, renewed
    assert again["role"] == "editor"
    new_token = invitation_token(outbox[-1])
    assert (await client.get(f"/v1/invitations/token/{old_token}")).status_code == 404

    assert (await client.delete(f"/v1/invitations/{first['id']}")).status_code == 204
    assert (await client.get(f"/v1/invitations/token/{new_token}")).json()["status"] == "revoked"
    async with signed_in("ben@example.com") as ben:
        assert (await ben.post(f"/v1/invitations/token/{new_token}/accept")).status_code == 409


async def test_the_last_owner_stays(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    owner = await make_user("ann@example.com")
    await login(client, "ann@example.com")
    project: dict[str, Any] = (await create_tree(client))["project"]
    url = f"/v1/projects/{project['id']}"
    response = await client.patch(f"{url}/members/{owner.id}", json={"role": "editor"})
    assert response.status_code == 409
    assert (await client.delete(f"{url}/members/{owner.id}")).status_code == 409


async def test_role_inside_shows_where_access_comes_from(
    client: httpx.AsyncClient, make_user: UserFactory, outbox: list[OutgoingEmail]
) -> None:
    """Someone with access to one specification only sees their role there on its
    project and study, not a role on the whole project."""
    await make_user("ann@example.com")
    await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    spec = tree["ppk"]
    await client.post(
        f"/v1/specs/{spec['id']}/invitations", json={"email": "ben@example.com", "role": "reviewer"}
    )
    token = invitation_token(outbox[-1])

    # Members of the project itself get no inner access
    owner_view = (await client.get(f"/v1/projects/{tree['project']['id']}")).json()
    assert owner_view["innerAccess"] is None

    async with signed_in("ben@example.com") as ben:
        await ben.post(f"/v1/invitations/token/{token}/accept")
        expected = {"role": "reviewer", "places": ["SPEC-1001-PPK"]}

        [project] = (await ben.get("/v1/projects")).json()["data"]
        assert project["myRole"] is None
        assert project["innerAccess"] == expected
        project = (await ben.get(f"/v1/projects/{tree['project']['id']}")).json()
        assert project["innerAccess"] == expected

        [study] = (await ben.get(f"/v1/projects/{tree['project']['id']}/studies")).json()
        assert study["myRole"] is None
        assert study["innerAccess"] == expected
        study = (await ben.get(f"/v1/studies/{tree['study_a']['id']}")).json()
        assert study["innerAccess"] == expected

        # ...but no role on the project itself, so not who has access to it
        project_url = f"/v1/projects/{tree['project']['id']}/members"
        assert (await ben.get(project_url)).status_code == 403
        assert (await ben.get(f"/v1/specs/{spec['id']}/members")).status_code == 200
