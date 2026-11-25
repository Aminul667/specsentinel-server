"""Inviting people to a project, study or specification, and managing who has access.

Access granted here is a row in that place's member table (project_members, study_members,
spec_members); app.modules.access works out the effective role from all of them.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.app_error import AppError
from app.core.security import generate_one_time_token, hash_one_time_token
from app.modules import access
from app.modules.auth.permissions import ROLE_RANK, Permission
from app.modules.notifications.inbox import INVITATIONS_PATH, account_for, notify
from app.modules.notifications.service import Notifier
from app.modules.projects.models import Project, ProjectMember
from app.modules.reviews.queries import claim_invited_reviews
from app.modules.sharing.models import Invitation
from app.modules.sharing.schemas import (
    InvitationAccepted,
    InvitationCreate,
    InvitationPreview,
    InvitationRead,
    InvitationStatus,
    MemberRead,
    MyInvitation,
    ShareInfo,
)
from app.modules.specs.models import Spec, SpecMember, spec_identifier
from app.modules.studies.models import Study, StudyMember
from app.modules.users.models import User
from app.modules.users.service import normalize_email
from app.shared.enums import MemberRole, NotificationKind, ShareScope

# Each place's member table and its column pointing at the place
_MEMBERS: dict[ShareScope, tuple[Any, Any]] = {
    ShareScope.PROJECT: (ProjectMember, ProjectMember.project_id),
    ShareScope.STUDY: (StudyMember, StudyMember.study_id),
    ShareScope.SPEC: (SpecMember, SpecMember.spec_id),
}


@dataclass
class _Place:
    scope: ShareScope
    id: uuid.UUID
    label: str
    access: access.Access


async def _place(
    db: AsyncSession, user_id: uuid.UUID, scope: ShareScope, scope_id: uuid.UUID
) -> _Place:
    """The project, study or specification, as this user sees it (404 if they can't)."""
    if scope == ShareScope.PROJECT:
        project, place_access = await access.get_project(db, user_id, scope_id)
        return _Place(scope, project.id, f"project {project.code}", place_access)
    if scope == ShareScope.STUDY:
        study, project, place_access = await access.get_study(db, user_id, scope_id)
        return _Place(scope, study.id, f"study {study.number} ({project.code})", place_access)
    spec, study, _project, place_access = await access.get_spec(db, user_id, scope_id)
    return _Place(scope, spec.id, spec_identifier(study.number, spec.dataset_type), place_access)


async def _label(db: AsyncSession, scope: ShareScope, scope_id: uuid.UUID) -> str | None:
    """The place's name for an invitation (no access check), or None if it was deleted."""
    if scope == ShareScope.PROJECT:
        code = await db.scalar(
            select(Project.code).where(Project.id == scope_id, Project.deleted_at.is_(None))
        )
        return f"project {code}" if code else None
    if scope == ShareScope.STUDY:
        row = (
            await db.execute(
                select(Study.number, Project.code)
                .join(Project, Project.id == Study.project_id)
                .where(
                    Study.id == scope_id, Study.deleted_at.is_(None), Project.deleted_at.is_(None)
                )
            )
        ).first()
        return f"study {row[0]} ({row[1]})" if row else None
    row = (
        await db.execute(
            select(Spec.dataset_type, Study.number)
            .join(Study, Study.id == Spec.study_id)
            .join(Project, Project.id == Study.project_id)
            .where(
                Spec.id == scope_id,
                Spec.deleted_at.is_(None),
                Study.deleted_at.is_(None),
                Project.deleted_at.is_(None),
            )
        )
    ).first()
    return spec_identifier(row[1], row[0]) if row else None


async def _member(
    db: AsyncSession, scope: ShareScope, scope_id: uuid.UUID, user_id: uuid.UUID
) -> Any:
    model, column = _MEMBERS[scope]
    return await db.scalar(select(model).where(column == scope_id, model.user_id == user_id))


async def grant(
    db: AsyncSession,
    scope: ShareScope,
    scope_id: uuid.UUID,
    user_id: uuid.UUID,
    role: MemberRole,
    added_by_id: uuid.UUID | None,
) -> None:
    """Give someone this role here, or raise theirs to it; never lowers a role. No commit."""
    member = await _member(db, scope, scope_id, user_id)
    if member is None:
        model, _column = _MEMBERS[scope]
        key = {
            ShareScope.PROJECT: "project_id",
            ShareScope.STUDY: "study_id",
            ShareScope.SPEC: "spec_id",
        }[scope]
        db.add(model(**{key: scope_id}, user_id=user_id, role=role, added_by_id=added_by_id))
    elif ROLE_RANK[role] > ROLE_RANK[member.role]:
        member.role = role


async def _owner_count(db: AsyncSession, scope: ShareScope, scope_id: uuid.UUID) -> int:
    model, column = _MEMBERS[scope]
    count = await db.scalar(
        select(func.count())
        .select_from(model)
        .where(column == scope_id, model.role == MemberRole.OWNER)
    )
    return count or 0


def _is_expired(invitation: Invitation) -> bool:
    return invitation.expires_at <= datetime.now(UTC)


# --- Who has access --------------------------------------------------------------------


async def list_members(
    db: AsyncSession, user_id: uuid.UUID, scope: ShareScope, scope_id: uuid.UUID
) -> ShareInfo:
    place = await _place(db, user_id, scope, scope_id)
    # Seeing it only through something inside it isn't access to it: no member list
    place.access.require(Permission.VIEW, "see who has access to it")
    model, column = _MEMBERS[scope]
    member_rows = (
        await db.execute(
            select(model, User)
            .join(User, User.id == model.user_id)
            .where(column == place.id)
            .order_by(User.name)
        )
    ).all()
    can_share = place.access.can(Permission.SHARE)
    invitations: list[InvitationRead] = []
    if can_share:
        invitation_rows = (
            await db.execute(
                select(Invitation, User.name)
                .outerjoin(User, User.id == Invitation.invited_by_id)
                .where(
                    Invitation.scope == scope,
                    Invitation.scope_id == place.id,
                    Invitation.accepted_at.is_(None),
                    Invitation.revoked_at.is_(None),
                )
                .order_by(Invitation.created_at.desc())
            )
        ).all()
        invitations = [
            InvitationRead(
                id=invitation.id,
                email=invitation.email,
                role=invitation.role,
                invited_by=inviter,
                created_at=invitation.created_at,
                expires_at=invitation.expires_at,
                expired=_is_expired(invitation),
            )
            for invitation, inviter in invitation_rows
        ]
    return ShareInfo(
        members=[
            MemberRead(
                user_id=user.id,
                name=user.name,
                email=user.email,
                image_url=user.image_url,
                role=member.role,
                added_at=member.created_at,
            )
            for member, user in member_rows
        ],
        invitations=invitations,
        can_share=can_share,
    )


async def change_role(
    db: AsyncSession,
    user_id: uuid.UUID,
    scope: ShareScope,
    scope_id: uuid.UUID,
    member_user_id: uuid.UUID,
    role: MemberRole,
) -> ShareInfo:
    place = await _place(db, user_id, scope, scope_id)
    place.access.require(Permission.SHARE, f"change who has access to {place.label}")
    member = await _member(db, scope, place.id, member_user_id)
    if member is None:
        raise AppError(404, "That person doesn't have access here.")
    if (
        member.role == MemberRole.OWNER
        and role != MemberRole.OWNER
        and await _owner_count(db, scope, place.id) == 1
    ):
        raise AppError(
            409, f"They're the only owner of {place.label}. Make someone else an owner first."
        )
    member.role = role
    await db.commit()
    return await list_members(db, user_id, scope, scope_id)


async def remove_member(
    db: AsyncSession,
    user_id: uuid.UUID,
    scope: ShareScope,
    scope_id: uuid.UUID,
    member_user_id: uuid.UUID,
) -> None:
    """Take someone's access away; anyone can remove themselves (leave)."""
    place = await _place(db, user_id, scope, scope_id)
    if member_user_id != user_id:
        place.access.require(Permission.SHARE, f"change who has access to {place.label}")
    member = await _member(db, scope, place.id, member_user_id)
    if member is None:
        raise AppError(404, "That person doesn't have access here.")
    if member.role == MemberRole.OWNER and await _owner_count(db, scope, place.id) == 1:
        raise AppError(
            409,
            f"The only owner of {place.label} can't be removed. Make someone else an owner first.",
        )
    await db.delete(member)
    await db.commit()


# --- Invitations -------------------------------------------------------------------------


async def issue_invitation(
    db: AsyncSession,
    inviter_id: uuid.UUID,
    scope: ShareScope,
    scope_id: uuid.UUID,
    email: str,
    role: MemberRole,
    *,
    keep_higher_role: bool = False,
) -> tuple[Invitation, str]:
    """Create the invitation, or renew the open one for this address (new link and expiry,
    and `role`, unless `keep_higher_role` and it already offers more).

    No access check, no commit and no email: callers do those. Returns the link's token.
    """
    invitation = await db.scalar(
        select(Invitation).where(
            Invitation.scope == scope,
            Invitation.scope_id == scope_id,
            Invitation.email == email,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
    )
    token = generate_one_time_token()
    if invitation is None:
        invitation = Invitation(scope=scope, scope_id=scope_id, email=email)
        db.add(invitation)
    if not (keep_higher_role and invitation.role and ROLE_RANK[invitation.role] > ROLE_RANK[role]):
        invitation.role = role
    invitation.token_hash = hash_one_time_token(token)
    invitation.invited_by_id = inviter_id
    invitation.expires_at = datetime.now(UTC) + timedelta(hours=settings.INVITATION_EXPIRE_HOURS)
    await db.flush()
    return invitation, token


async def invite(
    db: AsyncSession,
    inviter: User,
    scope: ShareScope,
    scope_id: uuid.UUID,
    data: InvitationCreate,
    notifier: Notifier,
) -> InvitationRead:
    """Invite someone by email. Inviting the same address again renews the invitation
    (new link, new expiry, the new role) and sends it again."""
    place = await _place(db, inviter.id, scope, scope_id)
    place.access.require(Permission.SHARE, f"invite people to {place.label}")
    email = normalize_email(data.email)

    model, column = _MEMBERS[scope]
    already = await db.scalar(
        select(model.user_id)
        .join(User, User.id == model.user_id)
        .where(column == place.id, User.email == email)
    )
    if already is not None:
        raise AppError(409, f"{email} already has access to {place.label}.")

    invitation, token = await issue_invitation(db, inviter.id, scope, place.id, email, data.role)
    send = partial(
        notifier.invitation_email,
        to=email,
        inviter=inviter.name,
        place=place.label,
        role=data.role.value,
        token=token,
    )
    # Someone with an account also sees it in the app (and can accept it there)
    account = await account_for(db, email)
    if account is None:
        send()
    else:
        await notify(
            db,
            user_id=account,
            kind=NotificationKind.INVITATION,
            title=f"{inviter.name} invited you to {place.label} as {data.role.value}",
            path=INVITATIONS_PATH,
            actor_id=inviter.id,
            send_email=send,
        )
    await db.commit()
    await db.refresh(invitation)
    return InvitationRead(
        id=invitation.id,
        email=email,
        role=invitation.role,
        invited_by=inviter.name,
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
        expired=False,
    )


async def revoke(db: AsyncSession, user_id: uuid.UUID, invitation_id: uuid.UUID) -> None:
    invitation = await db.get(Invitation, invitation_id)
    if invitation is None or invitation.accepted_at or invitation.revoked_at:
        raise AppError(404, "Invitation not found.")
    place = await _place(db, user_id, invitation.scope, invitation.scope_id)
    place.access.require(Permission.SHARE, f"change who has access to {place.label}")
    invitation.revoked_at = datetime.now(UTC)
    await db.commit()


async def _by_token(db: AsyncSession, token: str) -> Invitation:
    invitation = await db.scalar(
        select(Invitation).where(Invitation.token_hash == hash_one_time_token(token))
    )
    if invitation is None:
        raise AppError(404, "This invitation link isn't valid. Ask for a new one.")
    return invitation


async def preview(db: AsyncSession, token: str) -> InvitationPreview:
    """What a link invites to (no sign-in needed: the link itself is the secret)."""
    invitation = await _by_token(db, token)
    label = await _label(db, invitation.scope, invitation.scope_id)
    inviter = await db.scalar(select(User.name).where(User.id == invitation.invited_by_id))
    status: InvitationStatus = (
        "unavailable"
        if label is None
        else "revoked"
        if invitation.revoked_at
        else "accepted"
        if invitation.accepted_at
        else "expired"
        if _is_expired(invitation)
        else "pending"
    )
    return InvitationPreview(
        scope=invitation.scope,
        label=label or "something that's been deleted",
        role=invitation.role,
        email=invitation.email,
        invited_by=inviter,
        expires_at=invitation.expires_at,
        status=status,
    )


async def accept(db: AsyncSession, user: User, token: str) -> InvitationAccepted:
    """Accept as the signed-in user: only the invited, verified email address can."""
    return await _accept(db, user, await _by_token(db, token))


async def accept_mine(db: AsyncSession, user: User, invitation_id: uuid.UUID) -> InvitationAccepted:
    """Accept one of your invitations from the app (no link needed: it's to your email)."""
    invitation = await db.get(Invitation, invitation_id)
    if invitation is None or invitation.email != normalize_email(user.email):
        raise AppError(404, "Invitation not found.")
    return await _accept(db, user, invitation)


async def my_invitations(db: AsyncSession, user: User) -> list[MyInvitation]:
    """Open invitations to your email address, newest first (none until it's verified)."""
    if not user.email_verified:
        return []
    rows = (
        await db.execute(
            select(Invitation, User.name)
            .outerjoin(User, User.id == Invitation.invited_by_id)
            .where(
                Invitation.email == normalize_email(user.email),
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > datetime.now(UTC),
            )
            .order_by(Invitation.created_at.desc())
        )
    ).all()
    mine: list[MyInvitation] = []
    for invitation, inviter in rows:
        label = await _label(db, invitation.scope, invitation.scope_id)
        if label is None:
            continue  # deleted since
        mine.append(
            MyInvitation(
                id=invitation.id,
                scope=invitation.scope,
                label=label,
                role=invitation.role,
                invited_by=inviter,
                created_at=invitation.created_at,
                expires_at=invitation.expires_at,
            )
        )
    return mine


async def _accept(db: AsyncSession, user: User, invitation: Invitation) -> InvitationAccepted:
    label = await _label(db, invitation.scope, invitation.scope_id)
    if label is None:
        raise AppError(404, "What you were invited to has been deleted.")
    if invitation.revoked_at:
        raise AppError(409, "This invitation was cancelled. Ask for a new one.")
    if invitation.accepted_at:
        raise AppError(409, "This invitation has already been used.")
    if _is_expired(invitation):
        raise AppError(409, "This invitation has expired. Ask for a new one.")
    if normalize_email(user.email) != invitation.email:
        raise AppError(
            403,
            f"This invitation is for {invitation.email}. "
            "Sign in with that email address to accept it.",
            code="invitation_other_email",
        )
    # Trusting an email address needs it verified, whatever the sign-in setting is
    if not user.email_verified:
        raise AppError(
            403,
            "Verify your email address first, then accept the invitation.",
            code="email_not_verified",
        )

    await grant(
        db,
        invitation.scope,
        invitation.scope_id,
        user.id,
        invitation.role,
        invitation.invited_by_id,
    )
    invitation.accepted_at = datetime.now(UTC)
    invitation.accepted_by_id = user.id
    review_path = await claim_invited_reviews(db, invitation.id, user.id)
    await db.commit()
    return InvitationAccepted(
        scope=invitation.scope, scope_id=invitation.scope_id, label=label, path=review_path
    )
