import uuid

from fastapi import APIRouter, Request, Response

from app.api.deps import CurrentUserModelDep, DbSession
from app.core.rate_limit import SHARE_INVITE_LIMIT, limiter
from app.modules.notifications.service import NotifierDep
from app.modules.sharing import service
from app.modules.sharing.schemas import (
    InvitationAccepted,
    InvitationCreate,
    InvitationPreview,
    InvitationRead,
    MyInvitation,
    RoleUpdate,
    ShareInfo,
    SharePath,
)
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["sharing"], responses=ERROR_RESPONSES)


@router.get("/{place}/{place_id}/members", response_model=ShareInfo)
async def list_members(
    place: SharePath, place_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> ShareInfo:
    """Who has access to a project, study or specification, and (for owners) open invitations."""
    return await service.list_members(db, user.id, place.scope, place_id)


@router.post("/{place}/{place_id}/invitations", status_code=201, response_model=InvitationRead)
@limiter.limit(SHARE_INVITE_LIMIT)
async def invite(
    request: Request,
    place: SharePath,
    place_id: uuid.UUID,
    data: InvitationCreate,
    user: CurrentUserModelDep,
    db: DbSession,
    notifier: NotifierDep,
) -> InvitationRead:
    """Invite someone by email with a role (owners only). Inviting them again sends a new link."""
    return await service.invite(db, user, place.scope, place_id, data, notifier)


@router.patch("/{place}/{place_id}/members/{member_id}", response_model=ShareInfo)
async def change_role(
    place: SharePath,
    place_id: uuid.UUID,
    member_id: uuid.UUID,
    data: RoleUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> ShareInfo:
    """Change someone's role (owners only; the last owner stays an owner)."""
    return await service.change_role(db, user.id, place.scope, place_id, member_id, data.role)


@router.delete("/{place}/{place_id}/members/{member_id}", status_code=204)
async def remove_member(
    place: SharePath,
    place_id: uuid.UUID,
    member_id: uuid.UUID,
    user: CurrentUserModelDep,
    db: DbSession,
) -> Response:
    """Take someone's access away (owners), or leave (yourself). The last owner can't go."""
    await service.remove_member(db, user.id, place.scope, place_id, member_id)
    return Response(status_code=204)


@router.get("/invitations/mine", response_model=list[MyInvitation])
async def list_my_invitations(user: CurrentUserModelDep, db: DbSession) -> list[MyInvitation]:
    """Open invitations to your (verified) email address, newest first."""
    return await service.my_invitations(db, user)


@router.post("/invitations/{invitation_id}/accept", response_model=InvitationAccepted)
async def accept_my_invitation(
    invitation_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> InvitationAccepted:
    """Accept one of your invitations in the app, without its email link."""
    return await service.accept_mine(db, user, invitation_id)


@router.delete("/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(
    invitation_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> Response:
    """Cancel an invitation that hasn't been accepted (owners only)."""
    await service.revoke(db, user.id, invitation_id)
    return Response(status_code=204)


@router.get("/invitations/token/{token}", response_model=InvitationPreview)
async def preview_invitation(token: str, db: DbSession) -> InvitationPreview:
    """What an invitation link is for, and whether it can still be used. No sign-in needed."""
    return await service.preview(db, token)


@router.post("/invitations/token/{token}/accept", response_model=InvitationAccepted)
async def accept_invitation(
    token: str, user: CurrentUserModelDep, db: DbSession
) -> InvitationAccepted:
    """Accept an invitation as the signed-in user, whose verified email must be the invited one."""
    return await service.accept(db, user, token)
