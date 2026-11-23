"""What an exported file contains, independent of its format (both builders read this)."""

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.modules.specs.content import ColumnType, SpecContent
from app.shared.enums import SpecVersionStatus

STATUS_LABELS = {
    SpecVersionStatus.DRAFT: "Draft",
    SpecVersionStatus.IN_REVIEW: "In review",
    SpecVersionStatus.APPROVED: "Approved",
    SpecVersionStatus.CHANGES_REQUESTED: "Changes requested",
}

# Column widths (screen pixels) when the user hasn't set one, as in the app
LOCKED_DEFAULT_WIDTH = 176
DEFAULT_WIDTH = 220


@dataclass(frozen=True)
class Run:
    """A piece of text with one formatting."""

    text: str  # "\n" for a line break
    bold: bool = False
    italic: bool = False
    underline: bool = False
    code: bool = False
    subscript: bool = False
    superscript: bool = False

    @property
    def formatted(self) -> bool:
        return any(
            (self.bold, self.italic, self.underline, self.code, self.subscript, self.superscript)
        )


@dataclass(frozen=True)
class Paragraph:
    """One line of a cell or text: a list marker (with indentation) and its runs."""

    prefix: str
    runs: list[Run] = field(default_factory=list[Run])


def _run(node: dict[str, Any]) -> Run:
    if node.get("type") == "hardBreak":
        return Run("\n")
    marks = {mark["type"] for mark in node.get("marks") or []}
    return Run(
        node.get("text", ""),
        bold="bold" in marks,
        italic="italic" in marks,
        underline="underline" in marks,
        code="code" in marks,
        subscript="subscript" in marks,
        superscript="superscript" in marks,
    )


def _paragraphs(node: dict[str, Any], prefix: str = "") -> list[Paragraph]:
    kind = node.get("type")
    children: list[dict[str, Any]] = node.get("content") or []
    if kind == "paragraph":
        return [Paragraph(prefix, [_run(child) for child in children])]
    if kind in ("bulletList", "orderedList"):
        start = int((node.get("attrs") or {}).get("start", 1))
        result: list[Paragraph] = []
        for number, item in enumerate(children, start=start):
            marker = "• " if kind == "bulletList" else f"{number}. "
            result += _paragraphs(item, prefix + marker)
        return result
    result = []
    for index, child in enumerate(children):
        # Only the first line of a list item carries the marker
        result += _paragraphs(child, prefix if index == 0 else " " * len(prefix))
    return result


def rich_paragraphs(value: str) -> list[Paragraph]:
    """A stored rich-text document (already validated) as paragraphs of runs."""
    return _paragraphs(json.loads(value)) if value else []


def plain_paragraphs(value: str) -> list[Paragraph]:
    return (
        [Paragraph("", [Run(line)] if line else []) for line in value.split("\n")] if value else []
    )


@dataclass(frozen=True)
class Column:
    name: str
    width: int  # screen pixels
    locked: bool


@dataclass(frozen=True)
class ExportDocument:
    label: str  # SPEC-1001-PPK-v2
    title: str  # e.g. "PopPK specification, study 1001"
    status: SpecVersionStatus
    details: list[tuple[str, str]]  # (name, value) rows of the header
    sources: list[tuple[str, str, str]]  # name, model, description
    columns: list[Column]
    rows: list[list[list[Paragraph]]]  # per row, per column
    text_before: list[Paragraph]
    text_after: list[Paragraph]

    @property
    def marker(self) -> str | None:
        """Shown prominently on anything not approved, e.g. "DRAFT: not approved"."""
        if self.status == SpecVersionStatus.APPROVED:
            return None
        return f"{STATUS_LABELS[self.status].upper()}: not approved"

    @property
    def locked_count(self) -> int:
        return sum(column.locked for column in self.columns)


def _when(moment: datetime, who: str | None) -> str:
    text = moment.strftime("%d %b %Y %H:%M UTC")
    return f"{text} by {who}" if who else text


def build_document(
    *,
    content: SpecContent,
    label: str,
    title: str,
    status: SpecVersionStatus,
    project: str,
    study: str,
    updated: tuple[datetime, str | None],
    exported: tuple[datetime, str],
    approved: tuple[datetime, str | None] | None = None,
) -> ExportDocument:
    output = content.output
    details = [
        ("Dataset", output.dataset_name),
        ("Label", output.dataset_label or ""),
        ("Format", output.dataset_format or ""),
        ("Sort keys", ", ".join(output.sort_keys)),
        ("Project", project),
        ("Study", study),
        ("Status", STATUS_LABELS[status]),
        ("Approved", _when(*approved) if approved else ""),
        ("Last updated", _when(*updated)),
        ("Exported", _when(*exported)),
    ]
    columns = [
        Column(
            column.name,
            column.width or (LOCKED_DEFAULT_WIDTH if column.locked else DEFAULT_WIDTH),
            column.locked,
        )
        for column in content.columns
    ]
    rows = [
        [
            (rich_paragraphs if column.type == ColumnType.RICH_TEXT else plain_paragraphs)(
                row.values.get(column.id, "")
            )
            for column in content.columns
        ]
        for row in content.rows
    ]
    return ExportDocument(
        label=label,
        title=title,
        status=status,
        details=[(name, value) for name, value in details if value],
        sources=[
            (source.name, source.model or "", source.description or "")
            for source in content.sources
        ],
        columns=columns,
        rows=rows,
        text_before=rich_paragraphs(content.text_before),
        text_after=rich_paragraphs(content.text_after),
    )
