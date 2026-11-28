"""Projects: a development program (e.g. BX-100) inside a workspace. Contains studies."""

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


class Project(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        # One active project per code in a workspace (codes are stored uppercase)
        Index(
            "uq_projects_workspace_id_code",
            "workspace_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str | None] = mapped_column(String(200))
    compound: Mapped[str | None] = mapped_column(String(100))
    indication: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    # Ongoing when created; the owner completes it (read-only) and can re-open it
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


class ProjectStatusChange(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Each time a project was completed or re-opened, and by whom (kept, not shown yet)."""

    __tablename__ = "project_status_changes"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[ProjectStatus] = mapped_column(str_enum(ProjectStatus, length=16))
    to_status: Mapped[ProjectStatus] = mapped_column(str_enum(ProjectStatus, length=16))
    changed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


class ProjectMember(CreatedAtMixin, Base):
    """Access to the whole project: all its studies and specifications."""

    __tablename__ = "project_members"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[MemberRole] = mapped_column(str_enum(MemberRole))
    added_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
