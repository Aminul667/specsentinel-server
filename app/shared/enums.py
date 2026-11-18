"""Enums shared across modules (replaces `prisma/schema/enums.prisma`).

Stored in the database as strings (VARCHAR), so adding a value needs no enum-type migration.
"""

from enum import StrEnum


class PlatformRole(StrEnum):
    """Account-wide role. Access to specs is controlled per spec, not by this."""

    ADMIN = "admin"
    USER = "user"


class UserStatus(StrEnum):
    ACTIVE = "active"
    BLOCKED = "blocked"


class AuthProvider(StrEnum):
    GOOGLE = "google"


class AuthTokenType(StrEnum):
    EMAIL_VERIFICATION = "email_verification"
    PASSWORD_RESET = "password_reset"


class WorkspaceType(StrEnum):
    PERSONAL = "personal"
    ORGANIZATION = "organization"


class WorkspaceRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class SpecRole(StrEnum):
    """A user's role on one specific spec."""

    OWNER = "owner"
    EDITOR = "editor"
    REVIEWER = "reviewer"
    VIEWER = "viewer"
