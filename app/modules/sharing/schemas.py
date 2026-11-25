import uuid
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import EmailStr

from app.shared.enums import MemberRole, ShareScope
from app.shared.schemas import ApiModel


class SharePath(StrEnum):
    """The first part of a shared thing's address: /projects/{id}, /studies/{id}, /specs/{id}."""

    PROJECTS = "projects"
    STUDIES = "studies"
    SPECS = "specs"

    @property
    def scope(self) -> ShareScope:
        return {
            SharePath.PROJECTS: ShareScope.PROJECT,
            SharePath.STUDIES: ShareScope.STUDY,
            SharePath.SPECS: ShareScope.SPEC,
        }[self]


class InvitationCreate(ApiModel):
    email: EmailStr
    role: MemberRole


class RoleUpdate(ApiModel):
    role: MemberRole


class MemberRead(ApiModel):
    """Someone given access to this project, study or specification itself."""

    user_id: uuid.UUID
    name: str
    email: str
    image_url: str | None = None  # their picture, if any
    role: MemberRole
    added_at: datetime


class InvitationRead(ApiModel):
    """An invitation not accepted (or cancelled) yet."""

    id: uuid.UUID
    email: str
    role: MemberRole
    invited_by: str | None  # the inviter's name; None if their account is gone
    created_at: datetime
    expires_at: datetime
    expired: bool


class ShareInfo(ApiModel):
    """Who has access here (granted here, not through the project or study above)."""

    members: list[MemberRead]
    # Open invitations; only shown to people who can share (empty for others)
    invitations: list[InvitationRead]
    can_share: bool


InvitationStatus = Literal["pending", "expired", "accepted", "revoked", "unavailable"]


class InvitationPreview(ApiModel):
    """What an invitation link is for, shown before signing in or accepting."""

    scope: ShareScope
    label: str  # e.g. "project BX-100", "study 1001 (BX-100)", "SPEC-1001-PPK"
    role: MemberRole
    email: str  # only this address can accept it
    invited_by: str | None
    expires_at: datetime
    # unavailable: the project, study or specification has been deleted
    status: InvitationStatus


class MyInvitation(ApiModel):
    """An open invitation to your email address, to accept in the app."""

    id: uuid.UUID
    scope: ShareScope
    label: str  # e.g. "project BX-100", "SPEC-1001-PPK"
    role: MemberRole
    invited_by: str | None
    created_at: datetime
    expires_at: datetime


class InvitationAccepted(ApiModel):
    scope: ShareScope
    scope_id: uuid.UUID
    label: str
    # Where to go next when there's more to it than the place itself: the version a
    # reviewer was invited to review (app path, e.g. /specs/{id}/versions/2)
    path: str | None = None
