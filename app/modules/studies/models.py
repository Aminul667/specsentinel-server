"""Studies: a clinical study (e.g. 1001) inside a project. Contains specifications."""

import uuid

from sqlalchemy import ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.enums import MemberRole, ProjectStatus
from app.shared.models import (
    CreatedAtMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    str_enum,
)


class Study(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "studies"
    __table_args__ = (
        # One active study per number in a project (numbers are stored uppercase)
        Index(
            "uq_studies_project_id_number",
            "project_id",
            "number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[str] = mapped_column(String(40))
    title: Mapped[str | None] = mapped_column(String(200))
    phase: Mapped[str | None] = mapped_column(String(50))
    description: Mapped[str | None] = mapped_column(Text)
    # Ongoing when created; its owner completes it (read-only) and can re-open it
    status: Mapped[ProjectStatus] = mapped_column(
        str_enum(ProjectStatus, length=16),
        default=ProjectStatus.ONGOING,
        server_default=ProjectStatus.ONGOING.value,
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )

    @property
    def locked(self) -> bool:
        """Completed: nothing in it can change until it's re-opened."""
        return self.status == ProjectStatus.COMPLETED


class StudyStatusChange(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Each time a study was completed or re-opened, and by whom (kept, not shown yet)."""

    __tablename__ = "study_status_changes"

    study_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("studies.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[ProjectStatus] = mapped_column(str_enum(ProjectStatus, length=16))
    to_status: Mapped[ProjectStatus] = mapped_column(str_enum(ProjectStatus, length=16))
    changed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


class StudyMember(CreatedAtMixin, Base):
    """Access to one study and all its specifications."""

    __tablename__ = "study_members"

    study_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("studies.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[MemberRole] = mapped_column(str_enum(MemberRole))
    added_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
