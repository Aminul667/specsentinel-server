import uuid

from sqlalchemy import ForeignKey, Integer, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.modules.exports.schemas import ExportFormat
from app.shared.models import CreatedAtMixin, UUIDPrimaryKeyMixin, str_enum


class SpecExport(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A record of one export: who exported which version of a specification, as what."""

    __tablename__ = "spec_exports"

    spec_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("specs.id", ondelete="CASCADE"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer)
    format: Mapped[ExportFormat] = mapped_column(str_enum(ExportFormat, length=8))
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
