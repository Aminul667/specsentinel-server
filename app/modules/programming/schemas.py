import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from app.modules.reviews.schemas import PersonRead
from app.modules.specs.content import MAX_ROWS, RowId
from app.shared.enums import AssignmentRole, RowStatus
from app.shared.schemas import ApiModel, OptionalLongText

# The row colours offered as presets (their shades live in the client's theme), or "#rrggbb"
PRESET_COLORS = (
    "sky",
    "blue",
    "indigo",
    "violet",
    "purple",
    "fuchsia",
    "pink",
    "cyan",
    "teal",
    "plum",
)
RowColor = Annotated[
    str, StringConstraints(pattern=r"^(#[0-9a-fA-F]{6}|" + "|".join(PRESET_COLORS) + r")$")
]
MAX_ASSIGNED = 20


class StatusCounts(ApiModel):
    todo: int
    in_progress: int
    done: int
    blocked: int
    total: int  # the version's rows


class RowMarkRead(ApiModel):
    row_id: str
    status: RowStatus
    color: str | None
    note: str | None
    updated_at: datetime


class MyWorkspaceRead(ApiModel):
    """Your own marks on an approved version (rows without one are To do, no colour, no note)."""

    marks: list[RowMarkRead]
    counts: StatusCounts
    copied_from: int | None  # the version your marks were carried over from, if any


class MarksUpdate(ApiModel):
    """Set the status, colour or note of the rows picked; leave a field out to keep it."""

    row_ids: Annotated[list[RowId], Field(min_length=1, max_length=MAX_ROWS)]
    status: RowStatus | None = None
    color: RowColor | None = None  # null clears it
    note: OptionalLongText = None  # null or "" clears it

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if not {"status", "color", "note"} & self.model_fields_set:
            raise ValueError("Say what to change: status, colour or note.")
        return self


class AssignmentRead(ApiModel):
    person: PersonRead
    role: AssignmentRole
    assigned_at: datetime
    # Their progress in their workspace: only for owners (None for everyone else)
    counts: StatusCounts | None


class AssignmentsUpdate(ApiModel):
    """Everyone assigned to the version (replaces the list); they must have access already."""

    main_programmer_ids: Annotated[
        list[uuid.UUID], Field(default_factory=list[uuid.UUID], max_length=MAX_ASSIGNED)
    ]
    qc_programmer_ids: Annotated[
        list[uuid.UUID], Field(default_factory=list[uuid.UUID], max_length=MAX_ASSIGNED)
    ]
