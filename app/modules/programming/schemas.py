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
    # Bold
    "lagoon",
    "ocean",
    "denim",
    "cobalt",
    "navy",
    "royal",
    "amethyst",
    "grape",
    "orchid",
    "magenta",
)
RowColor = Annotated[
    str, StringConstraints(pattern=r"^(#[0-9a-fA-F]{6}|" + "|".join(PRESET_COLORS) + r")$")
]
MAX_ASSIGNED = 20
MAX_GROUPS = 50  # per workspace
GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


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
    group_id: uuid.UUID | None  # the group it's in (a row is in one group at most)
    updated_at: datetime


class RowGroupRead(ApiModel):
    id: uuid.UUID
    name: str
    color: str
    created_at: datetime


class MyWorkspaceRead(ApiModel):
    """Your own marks on an approved version (rows without one are To do, no colour, no note)."""

    marks: list[RowMarkRead]
    # Your groups, oldest first; their rows are the marks with their groupId
    groups: list[RowGroupRead]
    counts: StatusCounts
    copied_from: int | None  # the version your marks were carried over from, if any


class MarksUpdate(ApiModel):
    """Set the status, colour, note or group of the rows picked; leave a field out to keep it."""

    row_ids: Annotated[list[RowId], Field(min_length=1, max_length=MAX_ROWS)]
    status: RowStatus | None = None
    color: RowColor | None = None  # null clears it
    note: OptionalLongText = None  # null or "" clears it
    group_id: uuid.UUID | None = None  # one of your groups; null takes the rows out of theirs

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if not {"status", "color", "note", "group_id"} & self.model_fields_set:
            raise ValueError("Say what to change: status, colour, note or group.")
        return self


class RowGroupCreate(ApiModel):
    """A new group in your workspace, and the rows to put in it (moved from their group)."""

    name: GroupName
    color: RowColor
    row_ids: Annotated[list[RowId], Field(default_factory=list[RowId], max_length=MAX_ROWS)]


class RowGroupUpdate(ApiModel):
    """Rename or recolour a group; leave a field out to keep it."""

    name: GroupName | None = None
    color: RowColor | None = None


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
