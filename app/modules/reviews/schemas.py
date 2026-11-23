import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import EmailStr, Field, model_validator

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
    # Invited by email and not accepted yet (expired or cancelled invitations drop out)
    invited: Annotated[list[str], Field(default_factory=list[str])]
    outcome: ReviewOutcome | None
    decided_by: PersonRead | None
    decided_at: datetime | None
    comment: str | None


class ReviewSubmit(ApiModel):
    """People to review it: picked from those who can, and/or invited by email.

    An invited address gets a Reviewer invitation to this specification (whether or not it
    has an account) and joins the review once accepted. One that already has access only as
    a viewer is made a reviewer, if the submitter can share the specification.
    """

    reviewer_ids: Annotated[
        list[uuid.UUID], Field(default_factory=list[uuid.UUID], max_length=MAX_REVIEWERS)
    ]
    invite_emails: Annotated[
        list[EmailStr], Field(default_factory=list[EmailStr], max_length=MAX_REVIEWERS)
    ]
    change_note: OptionalLongText = None  # what changed, e.g. "Adds WT, fixes EVID"

    @model_validator(mode="after")
    def _someone_reviews(self) -> Self:
        count = len(self.reviewer_ids) + len(self.invite_emails)
        if count == 0:
            raise ValueError("Pick at least one reviewer, or invite one by email.")
        if count > MAX_REVIEWERS:
            raise ValueError(f"Pick at most {MAX_REVIEWERS} reviewers.")
        return self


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
