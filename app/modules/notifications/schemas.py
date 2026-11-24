import uuid
from datetime import datetime
from typing import Literal

from app.shared.enums import Delivery, NotificationKind
from app.shared.schemas import ApiModel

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


class UnreadCount(ApiModel):
    count: int


class NotificationSettingsRead(ApiModel):
    """How you get each kind by email; everything also shows in the app.

    Invitations aren't listed: their email carries the link to accept, so it's always sent.
    """

    mention: Delivery
    review_requested: Delivery
    review_decided: Delivery
    digest_hours: DigestHours


class NotificationSettingsUpdate(NotificationSettingsRead):
    pass
