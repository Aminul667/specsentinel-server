import uuid
from datetime import datetime
from typing import Literal

from app.shared.enums import Delivery, NotificationKind
from app.shared.schemas import ApiModel

# Which notifications to list
NotificationFilter = Literal["all", "unread", "read"]

# How often a digest may be sent: every hour, every 4 hours or once a day
DigestHours = Literal[1, 4, 24]


class NotificationRead(ApiModel):
    id: uuid.UUID
    kind: NotificationKind
    title: str
    body: str | None
    path: str  # the app page it opens
    actor: str | None  # who did it (their name), if anyone
    created_at: datetime
    read_at: datetime | None


class NotificationList(ApiModel):
    items: list[NotificationRead]  # newest first
    unread_count: int  # all unread, not only those listed
    total_count: int = 0  # all of them, read or not (so read = total - unread)


class UnreadCount(ApiModel):
    count: int


class NotificationSettingsRead(ApiModel):
    """How you get mention emails. Everything else is emailed straight away, and everything
    also shows in the app."""

    mention: Delivery
    digest_hours: DigestHours  # how often the mention digest may come


class NotificationSettingsUpdate(NotificationSettingsRead):
    pass
