import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.models import CreatedAtMixin, UUIDPrimaryKeyMixin


class SpecCommentThread(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A conversation about one cell of the table (`column_id` set) or a whole row.

    It belongs to the version it was started on: a new version starts without any.
    Open while `resolved_at` is None.
    """

    __tablename__ = "spec_comment_threads"

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_versions.id", ondelete="CASCADE"), index=True
    )
    # The row's and column's ids in the version's content (no foreign key: they live in its
    # JSON). A row deleted later leaves its threads behind.
    row_id: Mapped[str] = mapped_column(String(32))
    column_id: Mapped[str | None] = mapped_column(String(32))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


class SpecComment(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One comment in a thread (the first one starts it). Its author can edit it."""

    __tablename__ = "spec_comments"

    thread_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_comment_threads.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    body: Mapped[str] = mapped_column(Text)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SpecCommentMention(Base):
    """Someone @mentioned in a comment (emailed when added)."""

    __tablename__ = "spec_comment_mentions"

    comment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_comments.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
