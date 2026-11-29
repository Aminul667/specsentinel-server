"""What changed between two versions of a specification (e.g. v1 → v2).

A new version starts as a copy of the one before, keeping its rows' and columns' ids, so
rows and columns are matched by id: a row with the same id is the same variable, even if
it moved or every value changed.
"""

from bisect import bisect_left
from enum import StrEnum

from pydantic import Field

from app.modules.specs.content import SourceDataset, SpecColumn, SpecContent, SpecRow
from app.shared.schemas import ApiModel


class ChangeKind(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"
    UNCHANGED = "unchanged"


class FieldChange(ApiModel):
    """A single value that changed, e.g. the dataset label or the text before the table."""

    field: (
        str  # "datasetName", "datasetLabel", "datasetFormat", "sortKeys", "textBefore", "textAfter"
    )
    before: str | None
    after: str | None


class SourceChange(ApiModel):
    name: str
    kind: ChangeKind  # never "unchanged": those aren't listed
    before: SourceDataset | None
    after: SourceDataset | None


class ColumnChange(ApiModel):
    """Every column of either version: the newer one's, then those it removed."""

    column: SpecColumn  # as in the newer version (the older one for a removed column)
    kind: ChangeKind  # "changed": renamed, another type, or its list linked elsewhere
    before_name: str | None  # when renamed


class CellChange(ApiModel):
    column_id: str
    before: str  # "" when empty
    after: str


class RowChange(ApiModel):
    """Every row of either version, in the newer order; removed rows where they used to be."""

    id: str
    kind: ChangeKind
    number_before: int | None  # its "#" in the older version (None: added)
    number_after: int | None  # in the newer one (None: removed)
    moved: bool  # its place among the other rows changed
    values: dict[str, str]  # as in the newer version (the older one for a removed row)
    changes: list[CellChange] = Field(default_factory=list[CellChange])  # changed cells


class ComparisonSummary(ApiModel):
    rows_added: int
    rows_removed: int
    rows_changed: int
    rows_moved: int
    columns_added: int
    columns_removed: int
    columns_changed: int
    other_changes: int  # output dataset, sources and texts


class VersionComparison(ApiModel):
    base_number: int  # the older version
    base_label: str
    number: int  # the newer one
    label: str
    summary: ComparisonSummary
    output: list[FieldChange]  # only what changed
    sources: list[SourceChange]  # only what changed
    columns: list[ColumnChange]
    rows: list[RowChange]
    texts: list[FieldChange]  # text before / after the table, when changed


def _field(name: str, before: str | None, after: str | None) -> list[FieldChange]:
    return (
        []
        if (before or None) == (after or None)
        else [FieldChange(field=name, before=before, after=after)]
    )


def _output_changes(base: SpecContent, new: SpecContent) -> list[FieldChange]:
    b, a = base.output, new.output
    return [
        *_field("datasetName", b.dataset_name, a.dataset_name),
        *_field("datasetLabel", b.dataset_label, a.dataset_label),
        *_field("datasetFormat", b.dataset_format, a.dataset_format),
        *_field("sortKeys", ", ".join(b.sort_keys), ", ".join(a.sort_keys)),
    ]


def _source_changes(base: SpecContent, new: SpecContent) -> list[SourceChange]:
    before = {source.name: source for source in base.sources}
    after = {source.name: source for source in new.sources}
    changes: list[SourceChange] = []
    for name, source in after.items():
        old = before.get(name)
        if old is None:
            changes.append(
                SourceChange(name=name, kind=ChangeKind.ADDED, before=None, after=source)
            )
        elif old != source:
            changes.append(
                SourceChange(name=name, kind=ChangeKind.CHANGED, before=old, after=source)
            )
    changes += [
        SourceChange(name=name, kind=ChangeKind.REMOVED, before=source, after=None)
        for name, source in before.items()
        if name not in after
    ]
    return changes


def _column_changes(base: SpecContent, new: SpecContent) -> list[ColumnChange]:
    before = {column.id: column for column in base.columns}
    changes: list[ColumnChange] = []
    for column in new.columns:
        old = before.get(column.id)
        if old is None:
            changes.append(ColumnChange(column=column, kind=ChangeKind.ADDED, before_name=None))
            continue
        renamed = old.name != column.name
        changed = renamed or (old.type, old.values_from, old.values_column) != (
            column.type,
            column.values_from,
            column.values_column,
        )
        changes.append(
            ColumnChange(
                column=column,
                kind=ChangeKind.CHANGED if changed else ChangeKind.UNCHANGED,
                before_name=old.name if renamed else None,
            )
        )
    kept = {column.id for column in new.columns}
    changes += [
        ColumnChange(column=column, kind=ChangeKind.REMOVED, before_name=None)
        for column in base.columns
        if column.id not in kept
    ]
    return changes


def _staying_in_place(old_positions: list[int]) -> set[int]:
    """Of rows in both versions (their old positions, in the new order), the largest set that
    kept its order: the others moved. Longest increasing subsequence, O(n log n)."""
    tails: list[int] = []  # smallest tail value of an increasing run of each length
    tail_at: list[int] = []  # index (into old_positions) of that tail
    previous: list[int] = [-1] * len(old_positions)
    for index, value in enumerate(old_positions):
        length = bisect_left(tails, value)
        if length == len(tails):
            tails.append(value)
            tail_at.append(index)
        else:
            tails[length] = value
            tail_at[length] = index
        previous[index] = tail_at[length - 1] if length > 0 else -1
    kept: set[int] = set()
    index = tail_at[-1] if tail_at else -1
    while index != -1:
        kept.add(old_positions[index])
        index = previous[index]
    return kept


def _row_changes(
    base: SpecContent, new: SpecContent, compared_columns: list[str]
) -> list[RowChange]:
    old_index = {row.id: index for index, row in enumerate(base.rows)}
    new_ids = {row.id for row in new.rows}
    in_place = _staying_in_place([old_index[row.id] for row in new.rows if row.id in old_index])

    def changes_of(old: SpecRow, row: SpecRow) -> list[CellChange]:
        return [
            CellChange(
                column_id=column,
                before=old.values.get(column, ""),
                after=row.values.get(column, ""),
            )
            for column in compared_columns
            if old.values.get(column, "") != row.values.get(column, "")
        ]

    rows: list[RowChange] = []
    for number, row in enumerate(new.rows, start=1):
        position = old_index.get(row.id)
        if position is None:
            rows.append(
                RowChange(
                    id=row.id,
                    kind=ChangeKind.ADDED,
                    number_before=None,
                    number_after=number,
                    moved=False,
                    values=row.values,
                )
            )
            continue
        changes = changes_of(base.rows[position], row)
        rows.append(
            RowChange(
                id=row.id,
                kind=ChangeKind.CHANGED if changes else ChangeKind.UNCHANGED,
                number_before=position + 1,
                number_after=number,
                moved=position not in in_place,
                values=row.values,
                changes=changes,
            )
        )

    # Removed rows go back where they were: after the row that came before them
    for position, row in enumerate(base.rows):
        if row.id in new_ids:
            continue
        removed = RowChange(
            id=row.id,
            kind=ChangeKind.REMOVED,
            number_before=position + 1,
            number_after=None,
            moved=False,
            values=row.values,
        )
        # The row just before it is already placed (kept, or removed and placed earlier)
        if position == 0:
            rows.insert(0, removed)
        else:
            previous_id = base.rows[position - 1].id
            at = next(index for index, change in enumerate(rows) if change.id == previous_id)
            rows.insert(at + 1, removed)
    return rows


def compare(
    base: SpecContent,
    new: SpecContent,
    *,
    base_number: int,
    base_label: str,
    number: int,
    label: str,
) -> VersionComparison:
    columns = _column_changes(base, new)
    # Cells are compared in columns both versions have (an added or removed column is a
    # change of its own)
    shared = [
        change.column.id
        for change in columns
        if change.kind in (ChangeKind.UNCHANGED, ChangeKind.CHANGED)
    ]
    rows = _row_changes(base, new, shared)
    output = _output_changes(base, new)
    sources = _source_changes(base, new)
    texts = [
        *_field("textBefore", base.text_before, new.text_before),
        *_field("textAfter", base.text_after, new.text_after),
    ]
    return VersionComparison(
        base_number=base_number,
        base_label=base_label,
        number=number,
        label=label,
        summary=ComparisonSummary(
            rows_added=sum(row.kind == ChangeKind.ADDED for row in rows),
            rows_removed=sum(row.kind == ChangeKind.REMOVED for row in rows),
            rows_changed=sum(row.kind == ChangeKind.CHANGED for row in rows),
            rows_moved=sum(row.moved for row in rows),
            columns_added=sum(column.kind == ChangeKind.ADDED for column in columns),
            columns_removed=sum(column.kind == ChangeKind.REMOVED for column in columns),
            columns_changed=sum(column.kind == ChangeKind.CHANGED for column in columns),
            other_changes=len(output) + len(sources) + len(texts),
        ),
        output=output,
        sources=sources,
        columns=columns,
        rows=rows,
        texts=texts,
    )
