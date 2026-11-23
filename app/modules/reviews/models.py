import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.shared.enums import ReviewOutcome
from app.shared.models import CreatedAtMixin, UUIDPrimaryKeyMixin, str_enum


class SpecReview(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One submission of a version for review (created_at: when it was submitted).

    Open while `outcome` is None; then approved, changes requested or withdrawn. A version
    sent back for changes and resubmitted gets another one, so together they are its
    review history.
    """

    __tablename__ = "spec_reviews"
    __table_args__ = (
        Index(
            "uq_spec_reviews_open",
            "version_id",
            unique=True,
            postgresql_where=text("outcome IS NULL"),
        ),
    )

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_versions.id", ondelete="CASCADE"), index=True
    )
    submitted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    change_note: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[ReviewOutcome | None] = mapped_column(str_enum(ReviewOutcome, length=24))
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)


class SpecReviewReviewer(Base):
    """A reviewer the submitter picked for a review."""

    __tablename__ = "spec_review_reviewers"

    review_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_reviews.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )


class SpecReviewInvitee(Base):
    """A reviewer the submitter invited by email, who hasn't accepted the invitation yet.

    Accepting it turns the row into a SpecReviewReviewer (see `queries.claim_invited_reviews`).
    """

    __tablename__ = "spec_review_invitees"

    review_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spec_reviews.id", ondelete="CASCADE"), primary_key=True
    )
    invitation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invitations.id", ondelete="CASCADE"), primary_key=True, index=True
    )
