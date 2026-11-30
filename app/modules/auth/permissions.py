"""Roles → permissions.

Endpoints check a permission, never a role name, so changing what a role may do only
means editing these tables.

- PLATFORM_ROLE_PERMISSIONS: account-wide (checked with `require_permission`).
- MEMBER_ROLE_PERMISSIONS: on a project, a study or a specification (checked through
  `app.modules.access`, which works out the user's effective role there).
"""

from enum import StrEnum

from app.shared.enums import MemberRole, PlatformRole


class Permission(StrEnum):
    # Platform administration
    ADMIN_VIEW = "admin:view"  # the admin area and platform statistics
    USERS_MANAGE = "users:manage"  # block or unblock users, resend their verification email
    ROLES_MANAGE = "roles:manage"  # make or remove admins

    # On a project, study or specification
    VIEW = "view"
    EXPORT = "export"
    COMMENT = "comment"
    REVIEW = "review"
    EDIT = "edit"  # change it, and create things inside it (studies, specifications)
    SHARE = "share"
    DELETE = "delete"


_ADMIN = frozenset({Permission.ADMIN_VIEW, Permission.USERS_MANAGE})
PLATFORM_ROLE_PERMISSIONS: dict[PlatformRole, frozenset[Permission]] = {
    PlatformRole.SUPER_ADMIN: _ADMIN | {Permission.ROLES_MANAGE},
    PlatformRole.ADMIN: _ADMIN,
    PlatformRole.USER: frozenset(),
}

_VIEWER = frozenset({Permission.VIEW, Permission.EXPORT})
_REVIEWER = _VIEWER | {Permission.COMMENT, Permission.REVIEW}
_EDITOR = _REVIEWER | {Permission.EDIT}
_OWNER = _EDITOR | {Permission.SHARE, Permission.DELETE}

MEMBER_ROLE_PERMISSIONS: dict[MemberRole, frozenset[Permission]] = {
    MemberRole.VIEWER: _VIEWER,
    MemberRole.REVIEWER: _REVIEWER,
    MemberRole.EDITOR: _EDITOR,
    MemberRole.OWNER: _OWNER,
}

# Higher number = more rights; the effective role is the highest that applies
ROLE_RANK: dict[MemberRole, int] = {
    MemberRole.VIEWER: 1,
    MemberRole.REVIEWER: 2,
    MemberRole.EDITOR: 3,
    MemberRole.OWNER: 4,
}


def platform_permissions(role: PlatformRole) -> frozenset[Permission]:
    return PLATFORM_ROLE_PERMISSIONS.get(role, frozenset())


def highest_role(*roles: MemberRole | None) -> MemberRole | None:
    present = [role for role in roles if role is not None]
    return max(present, key=ROLE_RANK.__getitem__) if present else None


# What still works in a completed project, whatever the role
READ_ONLY = frozenset({Permission.VIEW, Permission.EXPORT, Permission.SHARE})


def member_permissions(role: MemberRole | None, *, locked: bool = False) -> list[str]:
    """What a role may do; `locked` (its project is completed) keeps only reading and sharing."""
    allowed = MEMBER_ROLE_PERMISSIONS[role] if role else frozenset[Permission]()
    return sorted(allowed & READ_ONLY if locked else allowed)
