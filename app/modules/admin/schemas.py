from datetime import date

from app.shared.enums import PlatformRole, UserStatus
from app.shared.schemas import ApiModel


class UserStatusUpdate(ApiModel):
    """Block a user (signed out everywhere, can't sign in) or let them back in."""

    status: UserStatus


class UserRoleUpdate(ApiModel):
    """Make someone an admin or super admin, or a normal user again."""

    role: PlatformRole


class UserCounts(ApiModel):
    total: int
    new_last_7_days: int
    new_last_30_days: int
    active_last_30_days: int  # signed in within 30 days
    unverified: int
    blocked: int
    admins: int  # admins and super admins


class ContentCounts(ApiModel):
    """How much there is, never what it is: admins don't see project contents."""

    projects: int
    studies: int
    specifications: int
    versions: int
    versions_in_review: int
    versions_approved: int


class DayCount(ApiModel):
    day: date
    count: int


class PlatformStats(ApiModel):
    """The admin dashboard's numbers."""

    users: UserCounts
    content: ContentCounts
    signups: list[DayCount]  # each of the last 30 days, oldest first (0 when none)
