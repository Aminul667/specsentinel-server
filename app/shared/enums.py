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


class MemberRole(StrEnum):
    """A user's role on a project, a study or a specification (see access rules)."""

    OWNER = "owner"
    EDITOR = "editor"
    REVIEWER = "reviewer"
    VIEWER = "viewer"


class DatasetType(StrEnum):
    """Kind of analysis dataset a specification describes. The value is used in the
    specification identifier (SPEC-<study>-<type>), so keep it short and uppercase."""

    PPK = "PPK"  # population PK
    PKPD = "PKPD"  # PK/PD
    ER = "ER"  # exposure-response
    OTH = "OTH"  # other


class ProjectStatus(StrEnum):
    """Where a project or a study stands; a completed one is read-only until it's re-opened."""

    ONGOING = "ongoing"
    COMPLETED = "completed"
    REOPENED = "reopened"


class SpecVersionStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"


class ReviewOutcome(StrEnum):
    """How a review ended (an open review has none)."""

    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    WITHDRAWN = "withdrawn"  # taken back by its submitter or an owner


class ShareScope(StrEnum):
    """What someone is invited to (or a member of): a whole project, one study, or one spec."""

    PROJECT = "project"
    STUDY = "study"
    SPEC = "spec"


class NotificationKind(StrEnum):
    """What an in-app notification (and its email) is about. Sign-in emails have none."""

    MENTION = "mention"
    REVIEW_REQUESTED = "review_requested"
    REVIEW_DECIDED = "review_decided"
    INVITATION = "invitation"
    ASSIGNED = "assigned"  # to work on an approved version (main or QC programmer)


class Delivery(StrEnum):
    """How someone gets a kind of notification by email (it's always in the app)."""

    IMMEDIATELY = "immediately"
    DIGEST = "digest"
    NEVER = "never"


class AssignmentRole(StrEnum):
    """What someone is assigned to do with an approved specification version."""

    MAIN_PROGRAMMER = "main_programmer"
    QC_PROGRAMMER = "qc_programmer"


class RowStatus(StrEnum):
    """Where a variable stands in someone's own workspace (each status has a fixed colour)."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    BLOCKED = "blocked"
