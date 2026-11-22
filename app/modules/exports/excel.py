"""The Excel file: Specification (header + table), Sources and Notes sheets."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.modules.exports.document import ExportDocument, Paragraph, Run
from app.modules.exports.theme import CODE_FONT, COLORS

PIXELS_PER_CHARACTER = 7  # Excel widths are in characters
TOP_WRAP = Alignment(wrap_text=True, vertical="top")
HEADER_FONT = Font(bold=True, color=COLORS["on_primary"])
HEADER_FILL = PatternFill("solid", fgColor=COLORS["primary"])
LABEL_FONT = Font(bold=True, color=COLORS["muted"])


def _inline_font(run: Run) -> InlineFont | None:
    if not run.formatted:
        return None
    vertical = "subscript" if run.subscript else "superscript" if run.superscript else None
    return InlineFont(
        b=run.bold or None,
        i=run.italic or None,
        u="single" if run.underline else None,
        vertAlign=vertical,
        rFont=CODE_FONT if run.code else None,
    )


def cell_value(paragraphs: list[Paragraph]) -> CellRichText | str:
    """Plain text, or rich text when any part is formatted (bold, sub/superscript...)."""
    parts: list[str | TextBlock] = []
    for index, paragraph in enumerate(paragraphs):
        if index:
            parts.append("\n")
        if paragraph.prefix:
            parts.append(paragraph.prefix)
        for run in paragraph.runs:
            font = _inline_font(run)
            parts.append(TextBlock(font, run.text) if font else run.text)
    if any(isinstance(part, TextBlock) for part in parts):
        return CellRichText(*parts)
    return "".join(str(part) for part in parts)


def _header_row(sheet: Worksheet, row: int, names: list[str]) -> None:
    for index, name in enumerate(names, start=1):
        cell = sheet.cell(row=row, column=index, value=name)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = TOP_WRAP


def _specification_sheet(sheet: Worksheet, doc: ExportDocument) -> None:
    sheet.title = "Specification"
    sheet.cell(row=1, column=1, value=doc.label).font = Font(bold=True, size=14)
    sheet.cell(row=2, column=1, value=doc.title).font = Font(color=COLORS["muted"])
    row = 3
    if doc.marker:
        sheet.cell(row=row, column=1, value=doc.marker).font = Font(
            bold=True, color=COLORS["danger"]
        )
        row += 1
    row += 1
    for name, value in doc.details:
        sheet.cell(row=row, column=1, value=name).font = LABEL_FONT
        sheet.cell(row=row, column=2, value=value)
        row += 1
    row += 1

    header = row
    _header_row(sheet, header, ["#", *(column.name for column in doc.columns)])
    for number, values in enumerate(doc.rows, start=1):
        sheet.cell(row=header + number, column=1, value=number).alignment = TOP_WRAP
        for index, paragraphs in enumerate(values, start=2):
            cell = sheet.cell(row=header + number, column=index)
            cell.value = cell_value(paragraphs)  # pyright: ignore[reportAttributeAccessIssue]
            cell.alignment = TOP_WRAP

    sheet.column_dimensions["A"].width = 14  # also holds the header's field names
    for index, column in enumerate(doc.columns, start=2):
        width = column.width / PIXELS_PER_CHARACTER
        sheet.column_dimensions[get_column_letter(index)].width = width
    last_column = get_column_letter(len(doc.columns) + 1)
    # Header row and locked columns stay in view, as in the app
    sheet.freeze_panes = f"{get_column_letter(doc.locked_count + 2)}{header + 1}"
    sheet.auto_filter.ref = f"A{header}:{last_column}{header + max(len(doc.rows), 1)}"
    sheet.print_title_rows = f"{header}:{header}"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True  # pyright: ignore[reportOptionalMemberAccess]


def _sources_sheet(sheet: Worksheet, doc: ExportDocument) -> None:
    _header_row(sheet, 1, ["Name", "Model", "Description"])
    for row, values in enumerate(doc.sources, start=2):
        for column, value in enumerate(values, start=1):
            sheet.cell(row=row, column=column, value=value).alignment = TOP_WRAP
    for letter, width in (("A", 20), ("B", 12), ("C", 70)):
        sheet.column_dimensions[letter].width = width
    sheet.freeze_panes = "A2"


def _notes_sheet(sheet: Worksheet, doc: ExportDocument) -> None:
    row = 1
    for title, paragraphs in (
        ("Text before the table", doc.text_before),
        ("Text after the table", doc.text_after),
    ):
        if not paragraphs:
            continue
        sheet.cell(row=row, column=1, value=title).font = Font(bold=True)
        cell = sheet.cell(row=row + 1, column=1)
        cell.value = cell_value(paragraphs)  # pyright: ignore[reportAttributeAccessIssue]
        cell.alignment = TOP_WRAP
        row += 3
    sheet.column_dimensions["A"].width = 100


def build_xlsx(doc: ExportDocument) -> bytes:
    book = Workbook()
    _specification_sheet(book.active, doc)  # pyright: ignore[reportArgumentType]
    _sources_sheet(book.create_sheet("Sources"), doc)
    if doc.text_before or doc.text_after:
        _notes_sheet(book.create_sheet("Notes"), doc)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
