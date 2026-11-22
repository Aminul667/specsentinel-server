import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.enums import MemberRole, ShareScope
from app.shared.models import CreatedAtMixin, UUIDPrimaryKeyMixin, str_enum


class Invitation(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """An emailed invitation to a project, study or specification, with a role.

    Only the hash of the link's token is stored. It can be accepted once, before it
    expires, by a signed-in user whose verified email is the invited one.
    """

    __tablename__ = "invitations"
    __table_args__ = (
        # One open invitation per person and place (inviting again renews it)
        Index(
            "uq_invitations_open",
            "scope",
            "scope_id",
            "email",
            unique=True,
            postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        ),
    )

    scope: Mapped[ShareScope] = mapped_column(str_enum(ShareScope, length=16))
    # The project, study or specification (no foreign key: it depends on `scope`)
    scope_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    email: Mapped[str] = mapped_column(String(320), index=True)  # lowercase
    role: Mapped[MemberRole] = mapped_column(str_enum(MemberRole))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
