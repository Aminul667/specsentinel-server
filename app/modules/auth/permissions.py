"""Roles → permissions.

Endpoints check a permission, never a role name, so changing what a role may do only
means editing these tables.

- PLATFORM_ROLE_PERMISSIONS: account-wide (checked with `require_permission`).
- SPEC_ROLE_PERMISSIONS: per spec (used by the specs module's access check).
"""

from enum import StrEnum

from app.shared.enums import PlatformRole, SpecRole


class Permission(StrEnum):
    # Platform administration
    USERS_MANAGE = "users:manage"
    LIBRARY_MANAGE = "library:manage"

    # Per spec
    SPEC_READ = "spec:read"
    SPEC_EXPORT = "spec:export"
    SPEC_COMMENT = "spec:comment"
    SPEC_REVIEW = "spec:review"
    SPEC_EDIT = "spec:edit"
    SPEC_SHARE = "spec:share"
    SPEC_APPROVE = "spec:approve"
    SPEC_DELETE = "spec:delete"


PLATFORM_ROLE_PERMISSIONS: dict[PlatformRole, frozenset[Permission]] = {
    PlatformRole.ADMIN: frozenset({Permission.USERS_MANAGE, Permission.LIBRARY_MANAGE}),
    PlatformRole.USER: frozenset(),
}

_VIEWER = frozenset({Permission.SPEC_READ, Permission.SPEC_EXPORT})
_REVIEWER = _VIEWER | {Permission.SPEC_COMMENT, Permission.SPEC_REVIEW}
_EDITOR = _REVIEWER | {Permission.SPEC_EDIT}
_OWNER = _EDITOR | {Permission.SPEC_SHARE, Permission.SPEC_APPROVE, Permission.SPEC_DELETE}

SPEC_ROLE_PERMISSIONS: dict[SpecRole, frozenset[Permission]] = {
    SpecRole.VIEWER: _VIEWER,
    SpecRole.REVIEWER: _REVIEWER,
    SpecRole.EDITOR: _EDITOR,
    SpecRole.OWNER: _OWNER,
}


def platform_permissions(role: PlatformRole) -> frozenset[Permission]:
    return PLATFORM_ROLE_PERMISSIONS.get(role, frozenset())
