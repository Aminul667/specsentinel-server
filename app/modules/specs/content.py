"""The content of a specification version: a JSON document stored in `SpecVersion.content`.

Validated here on every write, so the database only ever holds content in this shape.
`CONTENT_SCHEMA_VERSION` goes up when the shape changes in a way old documents need
migrating for. The document has one section per step of the specification wizard:

    {"output": {...}, "sources": [...], "columns": [...], "rows": [...],
     "text_before": "...", "text_after": "..."}

A version is created from its output (step 1), so `output` is always there; `sources`
starts empty and needs at least one entry once step 2 is saved. `columns` (step 3) are
the specification table's columns after the fixed row-number column "#" (shown, never
stored). `rows` are the variables: each holds plain-text values keyed by column id, so
renaming or moving a column keeps them; deleting a column removes its values.

A list column's cells pick from a list (`values_from`): its own values (`options`, one per
cell, e.g. Draft / Done), the source datasets (step 2) or the values in another text column
(e.g. Variable); the linked lists allow several values per cell, stored as "DM, EX". A
value that isn't in the list is kept (the editor marks it). Codelists and people are
planned as further kinds: each is a `ListSource` value plus how its values are found.

Locking a column freezes it and every column to its left (like freezing in a spreadsheet:
they stay in view while the rest scroll), so the locked columns are always the first ones;
they can still be renamed, but not moved or deleted.
"""

from enum import StrEnum
from typing import Annotated, Any, Protocol

from pydantic import (
    AfterValidator,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.modules.specs.rich_text import normalize_rich_text
from app.shared.schemas import ApiModel, OptionalLongText, OptionalShortText, OptionalTitle

# 2: a source dataset has a data model (SDTM, ADaM...) instead of a domain
# 3: sections per wizard step ("output", "sources") instead of one "basics" object
# 4: "status" columns are "list" columns, whose values can come from elsewhere
CONTENT_SCHEMA_VERSION = 4
MAX_SOURCES = 50
MAX_COLUMNS = 50
MAX_ROWS = 500
# Rich-text cells are stored as JSON, which needs more room than the text it holds;
# plain text and list cells have the smaller limit
MAX_CELL_LENGTH = 20000
MAX_TEXT_CELL_LENGTH = 5000
# The fixed first column of the specification table (row numbers): not stored in `columns`
ROW_NUMBER_COLUMN = "#"


def _strip(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _upper(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


# The standard spelling of the usual data models; anything else is kept as typed
KNOWN_MODELS = {"SDTM": "SDTM", "ADAM": "ADaM", "SEND": "SEND"}


def _known_model(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        return KNOWN_MODELS.get(value.upper(), value)
    return value


# A dataset file name without its extension: adpc, bx100_1001_ppk, PK-2024.final
DatasetName = Annotated[
    str,
    BeforeValidator(_strip),
    StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"),
]
# A NONMEM/SAS variable name: ID, TIME, EVID, DOSE_MG (stored upper case)
VariableName = Annotated[
    str,
    BeforeValidator(_upper),
    StringConstraints(max_length=32, pattern=r"^[A-Z][A-Z0-9_]*$"),
]


def _unique(values: list[str], what: str) -> list[str]:
    seen: set[str] = set()
    for value in values:
        key = value.casefold()
        if key in seen:
            raise ValueError(f"{what} {value} is listed twice.")
        seen.add(key)
    return values


class ContentModel(ApiModel):
    # Fields with defaults are always present in responses: say so in the OpenAPI schema
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


def _unique_sort_keys(keys: list[str]) -> list[str]:
    return _unique(keys, "Sort key")


class OutputDataset(ContentModel):
    """Step 1: the NONMEM dataset the specification produces."""

    dataset_name: DatasetName
    dataset_label: OptionalTitle = None
    # Usually CSV, XPT, SAS7BDAT or TXT (the client offers these); anything else is allowed
    dataset_format: Annotated[
        str, BeforeValidator(_strip), StringConstraints(min_length=1, max_length=40)
    ] = "CSV"
    # Variables the rows are sorted by, in order
    sort_keys: Annotated[
        list[VariableName],
        Field(default_factory=list, max_length=20),
        AfterValidator(_unique_sort_keys),
    ]


class SourceDataset(ContentModel):
    """A dataset the output is built from. Only its name: the data never comes here."""

    # Usually an SDTM domain (DM, PC) or ADaM dataset (ADSL); any name for other data
    name: DatasetName
    # The data model it follows: SDTM or ADaM usually; free text (e.g. "Raw") otherwise
    model: Annotated[OptionalShortText, BeforeValidator(_known_model)] = None
    description: OptionalLongText = None


def _unique_sources(sources: list[SourceDataset]) -> list[SourceDataset]:
    _unique([source.name for source in sources], "Source dataset")
    return sources


# Step 2 as saved: at least one source dataset
SourceList = Annotated[
    list[SourceDataset],
    Field(min_length=1, max_length=MAX_SOURCES),
    AfterValidator(_unique_sources),
]


ColumnName = Annotated[str, BeforeValidator(_strip), StringConstraints(min_length=1, max_length=60)]


ColumnId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,32}$")]


class ColumnType(StrEnum):
    """What a column holds. New columns are text."""

    TEXT = "text"
    # Values picked from a list: its own (`options`) or one linked by `values_from`
    LIST = "list"
    # Formatted text: a Tiptap document as JSON (see rich_text.py)
    RICH_TEXT = "rich_text"


MIN_COLUMN_WIDTH = 80
MAX_COLUMN_WIDTH = 800
ColumnWidth = Annotated[int, Field(ge=MIN_COLUMN_WIDTH, le=MAX_COLUMN_WIDTH)]

MAX_LIST_OPTIONS = 30
ListOption = Annotated[str, BeforeValidator(_strip), StringConstraints(min_length=1, max_length=40)]
ListOptions = Annotated[list[ListOption], Field(max_length=MAX_LIST_OPTIONS)]


class ListSource(StrEnum):
    """Where a list column's values come from."""

    # Its own fixed values (`options`), e.g. Draft / To check / Done: one per cell
    OWN = "own"
    # The version's source datasets (step 2): several per cell
    SOURCES = "sources"
    # The values in another text column of the table (`values_column`): several per cell
    COLUMN = "column"


# How several values share one cell: "DM, EX" (source and variable names have no commas)
LIST_SEPARATOR = ", "


class _ListSettings(Protocol):
    @property
    def type(self) -> ColumnType: ...
    @property
    def options(self) -> list[str]: ...
    @property
    def values_from(self) -> ListSource: ...
    @property
    def values_column(self) -> str | None: ...


def _check_type(column: _ListSettings) -> None:
    """A list column with its own values lists them (at least one, no repeats); one linked to
    another column names it; other columns have no list settings."""
    is_list = column.type == ColumnType.LIST
    own = column.values_from == ListSource.OWN
    if is_list and own:
        if not column.options:
            raise ValueError("A list column needs at least one value.")
        _unique(column.options, "List value")
    elif column.options:
        raise ValueError("Only list columns with their own values have a list of values.")
    if not is_list and not own:
        raise ValueError("Only list columns take their values from elsewhere.")
    if (column.values_from == ListSource.COLUMN) != (column.values_column is not None):
        raise ValueError("A list column linked to another column needs that column, and only then.")


class SpecColumn(ContentModel):
    """A column of the specification table (step 3), e.g. Label, Units, Derivation."""

    # Stable key: variable rows will store their values under it, so renaming is safe
    id: ColumnId
    name: ColumnName
    type: ColumnType = ColumnType.TEXT
    # The values a list column with its own values allows, in order (empty otherwise)
    options: Annotated[ListOptions, Field(default_factory=list)]
    values_from: ListSource = ListSource.OWN
    # The column whose values a list column offers (values_from "column")
    values_column: ColumnId | None = None
    # Locked (frozen): its position is fixed, and every column to its left is locked too
    locked: bool = False
    # Width in pixels set by dragging its edge in the editor; None: automatic.
    # The document view and exports use the widths as proportions.
    width: ColumnWidth | None = None

    @model_validator(mode="after")
    def _type_matches_options(self) -> "SpecColumn":
        _check_type(self)
        return self


class _Column(Protocol):
    @property
    def id(self) -> str | None: ...
    @property
    def name(self) -> str: ...
    @property
    def locked(self) -> bool: ...
    @property
    def type(self) -> ColumnType: ...
    @property
    def values_from(self) -> ListSource: ...
    @property
    def values_column(self) -> str | None: ...


def _valid_columns[T: _Column](columns: list[T]) -> list[T]:
    names = [column.name for column in columns]
    if any(name == ROW_NUMBER_COLUMN for name in names):
        raise ValueError(f"{ROW_NUMBER_COLUMN} is the row-number column; use another name.")
    _unique(names, "Column")
    ids = [column.id for column in columns if column.id]
    if len(ids) != len(set(ids)):
        raise ValueError("Each column needs its own id.")
    first_unlocked = next(
        (i for i, column in enumerate(columns) if not column.locked), len(columns)
    )
    if any(column.locked for column in columns[first_unlocked:]):
        raise ValueError("Every column to the left of a locked column must be locked too.")
    # A list linked to another column needs that column, holding plain text
    by_id = {column.id: column for column in columns if column.id}
    for column in columns:
        if column.values_from != ListSource.COLUMN:
            continue
        linked = by_id.get(column.values_column) if column.values_column else None
        if linked is None or linked is column:
            raise ValueError(f"{column.name} takes its values from a column that isn't there.")
        if linked.type != ColumnType.TEXT:
            raise ValueError(
                f"{column.name} takes its values from {linked.name}, which must stay a text column."
            )
    return columns


class ColumnInput(ApiModel):
    """A column as sent by the client: without an id it's new and gets one."""

    id: ColumnId | None = None
    name: ColumnName
    type: ColumnType = ColumnType.TEXT
    options: Annotated[ListOptions, Field(default_factory=list)]
    values_from: ListSource = ListSource.OWN
    values_column: ColumnId | None = None
    locked: bool = False
    width: ColumnWidth | None = None

    @model_validator(mode="after")
    def _type_matches_options(self) -> "ColumnInput":
        _check_type(self)
        return self


# Step 3 as saved: the whole list, in order (add, edit, move and delete all send it)
ColumnInputList = Annotated[
    list[ColumnInput], Field(max_length=MAX_COLUMNS), AfterValidator(_valid_columns)
]


RowId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,32}$")]
CellText = Annotated[str, StringConstraints(max_length=MAX_CELL_LENGTH)]


class SpecRow(ContentModel):
    """A row of the specification table (a variable): its values by column id.

    Empty cells are left out. Values are plain text, kept as typed.
    """

    id: RowId
    values: dict[str, CellText]


class SpecContent(ContentModel):
    """The whole document saved for a version."""

    output: OutputDataset
    # Empty until step 2 is saved (then at least one)
    sources: Annotated[
        list[SourceDataset],
        Field(default_factory=list, max_length=MAX_SOURCES),
        AfterValidator(_unique_sources),
    ]
    # Empty until step 3 is started
    columns: Annotated[
        list[SpecColumn],
        Field(default_factory=list, max_length=MAX_COLUMNS),
        AfterValidator(_valid_columns),
    ]
    # The variables, in order; empty until the first row is added
    rows: Annotated[list[SpecRow], Field(default_factory=list, max_length=MAX_ROWS)]
    # Optional rich text shown before and after the table (e.g. an introduction, notes)
    text_before: CellText = ""
    text_after: CellText = ""
    # Goes up with every change to the columns only, so cell and row saves by others don't
    # make a column change look like a conflict (column changes send the one they started from)
    columns_revision: int = 0

    @model_validator(mode="after")
    def _rows_match_columns(self) -> "SpecContent":
        column_ids = {column.id for column in self.columns}
        row_ids: set[str] = set()
        for row in self.rows:
            if row.id in row_ids:
                raise ValueError("Each row needs its own id.")
            row_ids.add(row.id)
            if not set(row.values) <= column_ids:
                raise ValueError("A row has a value for a column that doesn't exist.")
        normalize_rich_text(self.text_before)  # each raises if it isn't allowed rich text
        normalize_rich_text(self.text_after)
        rich_columns = {column.id for column in self.columns if column.type == ColumnType.RICH_TEXT}
        for row in self.rows:
            for column_id, value in row.values.items():
                if column_id in rich_columns:
                    normalize_rich_text(value)  # raises if it isn't allowed rich text
                elif len(value) > MAX_TEXT_CELL_LENGTH:
                    raise ValueError(
                        f"A text cell can hold up to {MAX_TEXT_CELL_LENGTH} characters; "
                        "use a rich-text column for longer text."
                    )
        return self


def read_content(content: dict[str, Any]) -> SpecContent | None:
    """The stored document, or None for a version saved before it had any content."""
    return SpecContent.model_validate(content) if content.get("output") else None
