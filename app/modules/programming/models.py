import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.enums import AssignmentRole, RowStatus
from app.shared.models import CreatedAtMixin, UUIDPrimaryKeyMixin, str_enum


class SpecAssignment(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Someone the owner assigned to an approved version, as main or QC programmer.

    Only a label of responsibility: their access to the specification is what it is.
    """

    __tablename__ = "spec_assignments"
    __table_args__ = (UniqueConstraint("version_id", "user_id", "role"),)

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_versions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[AssignmentRole] = mapped_column(str_enum(AssignmentRole, length=24))
    assigned_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


class RowGroup(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A group one person made in their own workspace on an approved version: a name and a
    colour. Its rows are the marks pointing at it (a row is in one group at most)."""

    __tablename__ = "row_groups"
    __table_args__ = (UniqueConstraint("version_id", "user_id", "name"),)

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_versions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(60))
    # A preset's name ("sky") or a custom "#rrggbb"
    color: Mapped[str] = mapped_column(String(16))


class RowMark(Base):
    """One person's own mark on one variable (row) of an approved version: private to them.

    No row: To do, no colour, no note, no group.
    """

    __tablename__ = "row_marks"

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_versions.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    row_id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the row's id in content
    status: Mapped[RowStatus] = mapped_column(str_enum(RowStatus, length=16))
    # A preset's name ("sky") or a custom "#rrggbb"; None: no colour
    color: Mapped[str | None] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text)
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("row_groups.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WorkspaceStart(Base):
    """When someone first opened their workspace on a version, and the version its marks were
    copied from (so they're copied once, even if every mark is cleared later)."""

    __tablename__ = "workspace_starts"

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_versions.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    copied_from: Mapped[int | None] = mapped_column(Integer)  # that version's number
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
