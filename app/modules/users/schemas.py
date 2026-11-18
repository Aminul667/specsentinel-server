import uuid
from datetime import datetime
from typing import Annotated

from pydantic import StringConstraints

from app.shared.enums import PlatformRole, UserStatus
from app.shared.schemas import ApiModel

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class UserRead(ApiModel):
    """A user as seen by platform admins."""

    id: uuid.UUID
    email: str
    name: str
    image_url: str | None
    email_verified: bool
    has_password: bool
    platform_role: PlatformRole
    status: UserStatus
    last_login_at: datetime | None
    created_at: datetime


class UserUpdate(ApiModel):
    name: Name | None = None
