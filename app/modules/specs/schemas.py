import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.modules.projects.schemas import ProjectRef
from app.modules.reviews.schemas import ReviewRead
from app.modules.specs.content import (
    MAX_ROWS,
    CellText,
    ColumnInputList,
    OutputDataset,
    RowId,
    SourceDataset,
    SourceList,
    SpecColumn,
    SpecRow,
)
from app.modules.studies.schemas import StudyRef
from app.shared.enums import MemberRole, SpecVersionStatus
from app.shared.schemas import ApiModel

# A specification's name: letters, digits, dots, dashes and underscores (spec-1001)
SpecName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$"
    ),
]


class SpecCreate(ApiModel):
    """A new specification: its name and its first version's number (spec-1001 and 1 make
    spec-1001-v1). Its versions' names must be unique in the study."""

    name: SpecName
    start_version: Annotated[int, Field(ge=1, le=999)] = 1


class SpecUpdate(ApiModel):
    """Rename it (every version's name follows)."""

    name: SpecName | None = None


class SpecVersionSummary(ApiModel):
    number: int
    label: str  # spec-1001-v2
    status: SpecVersionStatus
    # From the version's basics (None only for versions saved before basics existed)
    dataset_name: str | None
    dataset_format: str | None
    source_count: int
    column_count: int  # specification table columns (the fixed "#" isn't counted)
    row_count: int  # specification table rows (the variables)
    created_by: str | None  # the creator's name; None if their account is gone
    change_note: str | None = None  # from the latest submission for review, if it had one
    created_at: datetime
    updated_at: datetime


class SpecSummary(ApiModel):
    id: uuid.UUID
    identifier: str  # its name, e.g. spec-1001
    # spec-1001-v2 for the latest version; before the first one, the name it will have
    version_label: str
    start_version: int  # the first version's number
    current_version: int | None  # None until the first version is created
    current_status: SpecVersionStatus | None
    study: StudyRef
    project: ProjectRef
    my_role: MemberRole
    permissions: list[str]  # what my_role allows, so lists can offer the right actions
    created_at: datetime
    updated_at: datetime


class SpecRead(SpecSummary):
    profile: str
    versions: list[SpecVersionSummary]  # newest first
    # Why a new version can't be started now (None: it can, given edit permission)
    new_version_blocked: str | None


class SpecVersionCreate(OutputDataset):
    """Setup step 1: create v1 from its output dataset."""


class OutputUpdate(ApiModel):
    output: OutputDataset
    # The revision the edit started from; a mismatch means someone else saved meanwhile
    revision: int


class SourcesUpdate(ApiModel):
    sources: SourceList
    revision: int  # as in OutputUpdate


class ColumnsUpdate(ApiModel):
    """The whole column list in order: adding, editing, moving and deleting all send it."""

    columns: ColumnInputList
    # The columns_revision the change started from; a mismatch means someone else changed
    # the columns meanwhile (cell and row saves don't count)
    columns_revision: int


class RowCreate(ApiModel):
    """Insert a row at `position` (0 = first; omitted = at the end), optionally a copy."""

    position: Annotated[int, Field(ge=0)] | None = None
    copy_from: RowId | None = None  # duplicate this row's values
    # The new row's cells by column id (e.g. putting back a deleted row); over a copy's
    values: dict[str, CellText] = Field(default_factory=dict)


class RowValuesUpdate(ApiModel):
    """Cells to set, by column id; "" empties one. Cells not listed are kept."""

    values: dict[str, CellText]


class RowSaved(ApiModel):
    """What a cell save returns: only the row, and the version's new revision."""

    row: SpecRow
    revision: int
    updated_at: datetime


class RowCellsUpdate(RowValuesUpdate):
    row_id: RowId


class RowsUpdate(ApiModel):
    """Many rows at once (e.g. a paste): cells to set in existing rows, and new rows to add
    at the end (each as its cells by column id). Saved together, or not at all."""

    updates: Annotated[list[RowCellsUpdate], Field(default_factory=list, max_length=MAX_ROWS)]
    new_rows: Annotated[list[dict[str, CellText]], Field(default_factory=list, max_length=MAX_ROWS)]


class RowMove(ApiModel):
    position: Annotated[int, Field(ge=0)]  # where the row ends up (0 = first)


class TextsUpdate(ApiModel):
    """The rich text before / after the table: only the ones sent change; "" removes one."""

    text_before: CellText | None = None
    text_after: CellText | None = None


class SpecVersionRead(SpecVersionSummary):
    revision: int
    output: OutputDataset | None  # None only for versions saved before content existed
    sources: list[SourceDataset]  # empty until step 2 is saved
    columns: list[SpecColumn]  # step 3; the fixed row-number column "#" isn't listed
    rows: list[SpecRow]  # step 3: the variables, in order
    # Rich text (JSON) shown before and after the table; "" when not written
    text_before: str
    text_after: str
    columns_revision: int  # send it back with column changes
    spec: SpecSummary
    permissions: list[str]  # what you can do with this version (edit only while a draft)
    reviews: Annotated[list[ReviewRead], Field(default_factory=list[ReviewRead])]  # oldest first
