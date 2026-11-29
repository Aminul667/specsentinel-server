"""Specifications: an analysis dataset specification in a study, with numbered versions,
each called <name>-v<number> (spec-1001-v2). A specification starts with no versions; each
version is created from its basics (dataset name, format, sort keys, sources) and holds a
JSON document validated by app/modules/specs/content.py."""

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.enums import MemberRole, SpecVersionStatus
from app.shared.models import (
    CreatedAtMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    str_enum,
)


class Spec(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "specs"

    study_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("studies.id", ondelete="CASCADE"), index=True
    )
    # e.g. spec-1001; its versions are <name>-v<number>, unique in the study (checked in the
    # service: two specifications may share a name if their version numbers never meet)
    name: Mapped[str] = mapped_column(String(80))
    # The first version's number; the next ones count up from it
    start_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    profile: Mapped[str] = mapped_column(String(32), default="nonmem")
    # Denormalised from the latest version, so lists don't need to join versions.
    # Both None until the first version is created.
    current_version: Mapped[int | None] = mapped_column(Integer)
    current_status: Mapped[SpecVersionStatus | None] = mapped_column(str_enum(SpecVersionStatus))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


class SpecVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "spec_versions"
    __table_args__ = (UniqueConstraint("spec_id", "number"),)

    spec_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("specs.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[SpecVersionStatus] = mapped_column(
        str_enum(SpecVersionStatus), default=SpecVersionStatus.DRAFT
    )
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Increments on every save of a draft; a save must send the revision it started from
    revision: Mapped[int] = mapped_column(Integer, default=0)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    change_note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


class SpecMember(CreatedAtMixin, Base):
    """Access to one specification only."""

    __tablename__ = "spec_members"

    spec_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("specs.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[MemberRole] = mapped_column(str_enum(MemberRole))
    added_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


def version_label(name: str, version: int) -> str:
    """A version's name: spec-1001-v2."""
    return f"{name}-v{version}"
