"""The Word file, laid out like the version page's document view."""

from io import BytesIO

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt, RGBColor
from docx.table import Table, _Cell  # pyright: ignore[reportPrivateUsage]
from docx.text.paragraph import Paragraph as DocxParagraph

from app.modules.exports.document import ExportDocument, Paragraph
from app.modules.exports.theme import CODE_FONT, COLORS

ROW_NUMBER_WIDTH = Cm(1)
TABLE_FONT_SIZE = Pt(9)
# More columns than this and the document turns landscape
PORTRAIT_MAX_COLUMNS = 4


def _rgb(name: str) -> RGBColor:
    return RGBColor.from_string(COLORS[name])


def _write(paragraph: DocxParagraph, source: Paragraph, size: Pt | None = None) -> None:
    if source.prefix:
        paragraph.add_run(source.prefix).font.size = size
    for run in source.runs:
        if run.text == "\n":
            paragraph.add_run().add_break()
            continue
        out = paragraph.add_run(run.text)
        out.bold = run.bold or None
        out.italic = run.italic or None
        out.underline = run.underline or None
        # One setting in Word: clearing one would clear the other
        if run.subscript:
            out.font.subscript = True
        elif run.superscript:
            out.font.superscript = True
        if run.code:
            out.font.name = CODE_FONT
        out.font.size = size


def _fill_cell(cell: _Cell, paragraphs: list[Paragraph], size: Pt | None = TABLE_FONT_SIZE) -> None:
    for index, source in enumerate(paragraphs):
        paragraph = cell.paragraphs[0] if index == 0 else cell.add_paragraph()
        _write(paragraph, source, size)


def _shade(cell: _Cell, color: str) -> None:
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shading)  # pyright: ignore[reportPrivateUsage]


def _header_row(table: Table, names: list[str]) -> None:
    """Bold on the brand colour, repeated at the top of every page."""
    row = table.rows[0]
    row_properties = row._tr.get_or_add_trPr()  # pyright: ignore[reportPrivateUsage]
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    row_properties.append(repeat)
    for cell, name in zip(row.cells, names, strict=True):
        run = cell.paragraphs[0].add_run(name)
        run.bold = True
        run.font.size = TABLE_FONT_SIZE
        run.font.color.rgb = _rgb("on_primary")
        _shade(cell, COLORS["primary"])


def _table(doc: WordDocument, names: list[str], widths: list[Emu]) -> Table:
    table = doc.add_table(rows=1, cols=len(names))
    table.style = "Table Grid"
    table.autofit = False
    _header_row(table, names)
    for column, width in zip(table.columns, widths, strict=True):
        column.width = width
    return table


def _set_widths(table: Table, widths: list[Emu]) -> None:
    # Word reads each cell's width, not the column's
    for row in table.rows:
        for cell, width in zip(row.cells, widths, strict=True):
            cell.width = width


def build_docx(source: ExportDocument) -> bytes:
    doc = Document()
    section = doc.sections[0]
    if len(source.columns) > PORTRAIT_MAX_COLUMNS:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = section.page_height, section.page_width
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(2))
    page, left, right = section.page_width, section.left_margin, section.right_margin
    usable = Emu(int(page or 0) - int(left or 0) - int(right or 0))

    # Every page: which version, and whether it's approved
    header = section.header.paragraphs[0]
    header.add_run(source.label).font.size = Pt(8)
    if source.marker:
        marker = header.add_run(f"   {source.marker}")
        marker.bold = True
        marker.font.size = Pt(8)
        marker.font.color.rgb = _rgb("danger")

    doc.add_heading(source.label, level=0)
    doc.add_paragraph(source.title).runs[0].font.color.rgb = _rgb("muted")
    if source.marker:
        marker = doc.add_paragraph().add_run(source.marker)
        marker.bold = True
        marker.font.color.rgb = _rgb("danger")

    details = doc.add_table(rows=0, cols=2)
    for name, value in source.details:
        cells = details.add_row().cells
        label = cells[0].paragraphs[0].add_run(name)
        label.bold = True
        label.font.color.rgb = _rgb("muted")
        cells[1].paragraphs[0].add_run(value)
    _set_widths(details, [Emu(Cm(4)), Emu(usable - Cm(4))])

    doc.add_heading("Source datasets", level=1)
    widths = [Emu(int(usable * share)) for share in (0.2, 0.15, 0.65)]
    sources = _table(doc, ["Name", "Model", "Description"], widths)
    for values in source.sources:
        for cell, value in zip(sources.add_row().cells, values, strict=True):
            cell.paragraphs[0].add_run(value).font.size = TABLE_FONT_SIZE
    _set_widths(sources, widths)

    if source.text_before:
        doc.add_paragraph()
        for paragraph in source.text_before:
            _write(doc.add_paragraph(), paragraph)

    doc.add_heading("Specification", level=1)
    # Column widths keep the app's proportions, scaled to the page
    total = sum(column.width for column in source.columns) or 1
    room = usable - ROW_NUMBER_WIDTH
    widths = [Emu(ROW_NUMBER_WIDTH)] + [
        Emu(int(room * column.width / total)) for column in source.columns
    ]
    table = _table(doc, ["#", *(column.name for column in source.columns)], widths)
    for number, values in enumerate(source.rows, start=1):
        cells = table.add_row().cells
        cells[0].paragraphs[0].add_run(str(number)).font.size = TABLE_FONT_SIZE
        for cell, paragraphs in zip(cells[1:], values, strict=True):
            _fill_cell(cell, paragraphs)
    _set_widths(table, widths)

    if source.text_after:
        doc.add_paragraph()
        for paragraph in source.text_after:
            _write(doc.add_paragraph(), paragraph)

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
