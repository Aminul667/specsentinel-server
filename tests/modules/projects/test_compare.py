"""Comparing two versions: the comparison itself (no database), then the endpoint."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.specs.compare import ChangeKind, compare
from app.modules.specs.content import (
    OutputDataset,
    SourceDataset,
    SpecColumn,
    SpecContent,
    SpecRow,
)
from app.modules.specs.rich_text import plain_to_rich
from tests.conftest import UserFactory, login
from tests.modules.exports.test_exports import make_version
from tests.modules.projects.test_spec_versions import approve_latest


def content(
    columns: list[tuple[str, str]],
    rows: list[tuple[str, dict[str, str]]],
    *,
    label: str | None = None,
    sources: tuple[str, ...] = ("PC",),
    text_after: str = "",
) -> SpecContent:
    return SpecContent(
        output=OutputDataset(dataset_name="adppk", dataset_label=label, sort_keys=[]),
        sources=[SourceDataset(name=name) for name in sources],
        columns=[SpecColumn(id=column_id, name=name, options=[]) for column_id, name in columns],
        rows=[SpecRow(id=row_id, values=values) for row_id, values in rows],
        text_after=text_after,
    )


BASE = content(
    [("var", "Variable"), ("lab", "Label")],
    [
        ("r1", {"var": "ID", "lab": "Subject"}),
        ("r2", {"var": "TIME", "lab": "Time"}),
        ("r3", {"var": "DV", "lab": "Concentration"}),
        ("r4", {"var": "AMT", "lab": "Dose"}),
    ],
)
# TIME moved to the top, DV removed, AMT's label changed, CMT added; Label renamed,
# Unit added; a new label, source and text after the table
NEW = content(
    [("var", "Variable"), ("lab", "Description"), ("unit", "Unit")],
    [
        ("r2", {"var": "TIME", "lab": "Time", "unit": "h"}),
        ("r1", {"var": "ID", "lab": "Subject"}),
        ("r4", {"var": "AMT", "lab": "Dose amount", "unit": "mg"}),
        ("r5", {"var": "CMT", "lab": "Compartment"}),
    ],
    label="PopPK dataset",
    sources=("PC", "EX"),
    text_after=plain_to_rich("Notes"),
)


def test_rows_columns_and_the_rest() -> None:
    result = compare(BASE, NEW, base_number=1, base_label="v1", number=2, label="v2")

    assert [(c.column.id, c.kind, c.before_name) for c in result.columns] == [
        ("var", ChangeKind.UNCHANGED, None),
        ("lab", ChangeKind.CHANGED, "Label"),
        ("unit", ChangeKind.ADDED, None),
    ]
    # Newer order, with the removed row back where it was (after TIME, which preceded it)
    assert [(r.id, r.kind, r.number_before, r.number_after, r.moved) for r in result.rows] == [
        ("r2", ChangeKind.UNCHANGED, 2, 1, True),
        ("r3", ChangeKind.REMOVED, 3, None, False),
        ("r1", ChangeKind.UNCHANGED, 1, 2, False),
        ("r4", ChangeKind.CHANGED, 4, 3, False),
        ("r5", ChangeKind.ADDED, None, 4, False),
    ]
    # Only cells in columns both versions have (the new Unit column is a change of its own)
    [cell] = result.rows[3].changes
    assert (cell.column_id, cell.before, cell.after) == ("lab", "Dose", "Dose amount")

    assert [(f.field, f.before, f.after) for f in result.output] == [
        ("datasetLabel", None, "PopPK dataset")
    ]
    assert [(s.name, s.kind) for s in result.sources] == [("EX", ChangeKind.ADDED)]
    assert [(t.field, t.after) for t in result.texts] == [("textAfter", plain_to_rich("Notes"))]
    summary = result.summary
    assert (summary.rows_added, summary.rows_removed, summary.rows_changed, summary.rows_moved) == (
        1,
        1,
        1,
        1,
    )
    assert (summary.columns_added, summary.columns_changed, summary.other_changes) == (1, 1, 3)


def test_the_same_content_has_no_changes() -> None:
    result = compare(BASE, BASE, base_number=1, base_label="v1", number=2, label="v2")
    assert {row.kind for row in result.rows} == {ChangeKind.UNCHANGED}
    assert not any(row.moved for row in result.rows)
    assert result.output == result.sources == result.texts == []


async def test_compare_endpoint(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec, _ = await make_version(client)
    url = f"/v1/specs/{spec['id']}/versions"
    await approve_latest(db, spec["id"], 1)
    v2 = (await client.post(f"{url}/next", json={})).json()
    assert v2["number"] == 2
    await client.put(f"{url}/2/texts", json={"textBefore": "", "textAfter": ""})
    variable = v2["columns"][0]["id"]
    await client.post(f"{url}/2/rows", json={"values": {variable: "WT"}})

    result = (await client.get(f"{url}/2/compare", params={"base": 1})).json()
    assert (result["baseLabel"], result["label"]) == ("SPEC-1001-PPK-v1", "SPEC-1001-PPK-v2")
    assert [row["kind"] for row in result["rows"]] == ["unchanged", "added"]
    assert result["rows"][1]["values"] == {variable: "WT"}
    assert [text["field"] for text in result["texts"]] == ["textAfter"]

    # Not with itself, nor with a version that doesn't exist
    assert (await client.get(f"{url}/2/compare", params={"base": 2})).status_code == 422
    assert (await client.get(f"{url}/2/compare", params={"base": 9})).status_code == 404
