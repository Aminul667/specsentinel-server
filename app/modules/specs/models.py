"""Specifications: one analysis dataset specification for one study, with numbered
versions. A specification starts with no versions; each version is created from its
basics (dataset name, format, sort keys, sources) and holds a JSON document validated by
app/modules/specs/content.py."""

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.enums import DatasetType, MemberRole, SpecVersionStatus
from app.shared.models import (
    CreatedAtMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    str_enum,
)

SPEC_PREFIX = "SPEC"


class Spec(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "specs"
    __table_args__ = (
        # One active specification per dataset type in a study
        Index(
            "uq_specs_study_id_dataset_type",
            "study_id",
            "dataset_type",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    study_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("studies.id", ondelete="CASCADE"), index=True
    )
    dataset_type: Mapped[DatasetType] = mapped_column(str_enum(DatasetType, length=8))
    custom_name: Mapped[str | None] = mapped_column(String(200))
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


def spec_identifier(study_number: str, dataset_type: DatasetType) -> str:
    """SPEC-1001-PPK"""
    return f"{SPEC_PREFIX}-{study_number}-{dataset_type.value}"


def version_label(identifier: str, version: int) -> str:
    """SPEC-1001-PPK-v2"""
    return f"{identifier}-v{version}"
