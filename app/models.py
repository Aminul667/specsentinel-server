"""Imports every model so SQLAlchemy and Alembic know about all tables.

Add each new module's `models` here.
"""

from app.core.database import Base
from app.modules.auth.models import AuthIdentity, AuthToken, RefreshToken
from app.modules.users.models import User
from app.modules.workspaces.models import Workspace, WorkspaceMember

__all__ = [
    "AuthIdentity",
    "AuthToken",
    "Base",
    "RefreshToken",
    "User",
    "Workspace",
    "WorkspaceMember",
]
