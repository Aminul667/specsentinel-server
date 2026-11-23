import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, model_validator

from app.shared.enums import MemberRole, ReviewOutcome
from app.shared.schemas import ApiModel, OptionalLongText

MAX_REVIEWERS = 20


class PersonRead(ApiModel):
    user_id: uuid.UUID
    name: str
    email: str


class ReviewerCandidate(PersonRead):
    role: MemberRole  # their role on the specification


class ReviewRead(ApiModel):
    """One submission for review and how it ended (`outcome` None: still open)."""

    id: uuid.UUID
    submitted_by: PersonRead | None  # None if their account is gone
    submitted_at: datetime
    change_note: str | None
    reviewers: list[PersonRead]
    outcome: ReviewOutcome | None
    decided_by: PersonRead | None
    decided_at: datetime | None
    comment: str | None


class ReviewSubmit(ApiModel):
    reviewer_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=MAX_REVIEWERS)]
    change_note: OptionalLongText = None  # what changed, e.g. "Adds WT, fixes EVID"


class Decision(StrEnum):
    APPROVE = "approve"
    REQUEST_CHANGES = "request_changes"


class ReviewDecision(ApiModel):
    decision: Decision
    comment: OptionalLongText = None  # required when requesting changes

    @model_validator(mode="after")
    def _changes_need_a_comment(self) -> Self:
        if self.decision == Decision.REQUEST_CHANGES and not self.comment:
            raise ValueError("Say what needs to change.")
        return self
