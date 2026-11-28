"""Imports every model so SQLAlchemy and Alembic know about all tables.

Add each new module's `models` here.
"""

from app.core.database import Base
from app.modules.auth.models import AuthIdentity, AuthToken, RefreshToken
from app.modules.comments.models import SpecComment, SpecCommentMention, SpecCommentThread
from app.modules.exports.models import SpecExport
from app.modules.notifications.models import Notification, NotificationSettings
from app.modules.programming.models import RowGroup, RowMark, SpecAssignment, WorkspaceStart
from app.modules.projects.models import Project, ProjectMember, ProjectStatusChange
from app.modules.reviews.models import SpecReview, SpecReviewInvitee, SpecReviewReviewer
from app.modules.sharing.models import Invitation
from app.modules.specs.models import Spec, SpecMember, SpecVersion
from app.modules.studies.models import Study, StudyMember, StudyStatusChange
from app.modules.users.models import User
from app.modules.workspaces.models import Workspace, WorkspaceMember

__all__ = [
    "AuthIdentity",
    "AuthToken",
    "Base",
    "Invitation",
    "Notification",
    "NotificationSettings",
    "Project",
    "ProjectMember",
    "ProjectStatusChange",
    "RefreshToken",
    "RowGroup",
    "RowMark",
    "Spec",
    "SpecAssignment",
    "SpecComment",
    "SpecCommentMention",
    "SpecCommentThread",
    "SpecExport",
    "SpecMember",
    "SpecReview",
    "SpecReviewInvitee",
    "SpecReviewReviewer",
    "SpecVersion",
    "Study",
    "StudyMember",
    "StudyStatusChange",
    "User",
    "Workspace",
    "WorkspaceMember",
    "WorkspaceStart",
]
