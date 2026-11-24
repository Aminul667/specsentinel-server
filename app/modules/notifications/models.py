import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.enums import Delivery, NotificationKind
from app.shared.models import CreatedAtMixin, UUIDPrimaryKeyMixin, str_enum


class Notification(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Something for one user to see in the app (the bell), e.g. a mention or a review request.

    Written when it happens, with its text ready to show; `path` is the app page it opens.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        # The digest job's lookup: notifications still waiting to be emailed
        Index(
            "ix_notifications_digest_pending", "user_id", postgresql_where=text("digest_pending")
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[NotificationKind] = mapped_column(str_enum(NotificationKind, length=32))
    title: Mapped[str] = mapped_column(String(300))  # "Ann mentioned you on SPEC-1001-PPK-v2"
    body: Mapped[str | None] = mapped_column(Text)  # e.g. the comment
    path: Mapped[str] = mapped_column(String(500))  # "/specs/…/versions/2?thread=…"
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Waiting for the user's next digest email (their setting for this kind is "digest")
    digest_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class NotificationSettings(Base):
    """How one user gets each kind of notification by email. No row: the defaults."""

    __tablename__ = "notification_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    mention: Mapped[Delivery] = mapped_column(str_enum(Delivery, length=16))
    review_requested: Mapped[Delivery] = mapped_column(str_enum(Delivery, length=16))
    review_decided: Mapped[Delivery] = mapped_column(str_enum(Delivery, length=16))
    # How often a digest may be sent (hours)
    digest_hours: Mapped[int] = mapped_column(Integer)
