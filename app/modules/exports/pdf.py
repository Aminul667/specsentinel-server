"""The PDF file: the same document as the Word one, ready to read, print or file."""

from functools import cache
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Flowable, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.platypus import Paragraph as PdfParagraph

from app.modules.exports.document import ExportDocument, Paragraph, Run
from app.modules.exports.theme import COLORS

# More columns than this and the page turns landscape (as in the Word file)
PORTRAIT_MAX_COLUMNS = 4
MARGIN = 2 * cm
ROW_NUMBER_WIDTH = 1 * cm
# The fonts: built-in PDF fonts only cover Latin-1, and specifications need more (Greek such as θ,
# ≤ ≥ µ ±). The first installed family is used: DejaVu (the server image installs it), then
# Windows' Arial and Consolas (development), then Bitstream Vera, which reportlab ships
# (no Greek) with the built-in Courier for code.
FONT = "SpecSans"
CODE_FONT = "SpecMono"
STYLES = ("", "-Bold", "-Italic", "-BoldItalic")
_DEJAVU = Path("/usr/share/fonts/truetype/dejavu")
_WINDOWS = Path("C:/Windows/Fonts")
_VERA = Path(reportlab.__file__).parent / "fonts"
# Regular, bold, italic, bold italic (a missing style falls back to the regular file)
TEXT_FAMILIES = (
    tuple(
        _DEJAVU / f
        for f in (
            "DejaVuSans.ttf",
            "DejaVuSans-Bold.ttf",
            "DejaVuSans-Oblique.ttf",
            "DejaVuSans-BoldOblique.ttf",
        )
    ),
    tuple(_WINDOWS / f for f in ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf")),
    tuple(_VERA / f for f in ("Vera.ttf", "VeraBd.ttf", "VeraIt.ttf", "VeraBI.ttf")),
)
CODE_FAMILIES = (
    tuple(
        _DEJAVU / f
        for f in (
            "DejaVuSansMono.ttf",
            "DejaVuSansMono-Bold.ttf",
            "DejaVuSansMono-Oblique.ttf",
            "DejaVuSansMono-BoldOblique.ttf",
        )
    ),
    tuple(_WINDOWS / f for f in ("consola.ttf", "consolab.ttf", "consolai.ttf", "consolaz.ttf")),
)


def _register_family(name: str, families: tuple[tuple[Path, ...], ...]) -> bool:
    """Register the first family whose regular font exists under `name`; False if none does."""
    for files in families:
        regular = files[0]
        if not regular.is_file():
            continue
        for style, file in zip(STYLES, files, strict=True):
            pdfmetrics.registerFont(TTFont(name + style, str(file if file.is_file() else regular)))
        pdfmetrics.registerFontFamily(
            name,
            normal=name,
            bold=f"{name}-Bold",
            italic=f"{name}-Italic",
            boldItalic=f"{name}-BoldItalic",
        )
        return True
    return False


@cache
def _code_font() -> str:
    """Register the fonts (once); the code font's name: ours, or the built-in Courier."""
    _register_family(FONT, TEXT_FAMILIES)
    return CODE_FONT if _register_family(CODE_FONT, CODE_FAMILIES) else "Courier"


def _color(name: str) -> colors.Color:
    return colors.HexColor(f"#{COLORS[name]}")


def _style(name: str, size: float, **options: Any) -> ParagraphStyle:
    options.setdefault("fontName", FONT)
    return ParagraphStyle(name, fontSize=size, leading=size * 1.45, **options)


BODY = _style("body", 10, spaceAfter=4)
CELL = _style("cell", 8.5)
HEADER_CELL = _style("header", 8.5, fontName=f"{FONT}-Bold", textColor=_color("on_primary"))
DETAIL_NAME = _style("detail", 9.5, fontName=f"{FONT}-Bold", textColor=_color("muted"))
DETAIL_VALUE = _style("value", 9.5)
TITLE = _style("title", 20, fontName=f"{FONT}-Bold", spaceAfter=4)
SUBTITLE = _style("subtitle", 11, textColor=_color("muted"), spaceAfter=6)
MARKER = _style("marker", 11, fontName=f"{FONT}-Bold", textColor=_color("danger"), spaceAfter=8)
HEADING = _style("heading", 13, fontName=f"{FONT}-Bold", spaceBefore=14, spaceAfter=6)


def _markup(run: Run) -> str:
    """A run as reportlab's paragraph markup."""
    if run.text == "\n":
        return "<br/>"
    text = escape(run.text)
    if run.code:
        text = f'<font face="{_code_font()}">{text}</font>'
    for flag, tag in (
        (run.bold, "b"),
        (run.italic, "i"),
        (run.underline, "u"),
        (run.subscript, "sub"),
        (run.superscript, "super"),
    ):
        if flag:
            text = f"<{tag}>{text}</{tag}>"
    return text


def _paragraph(source: Paragraph, style: ParagraphStyle) -> PdfParagraph:
    # Indentation of nested list items: keep the spaces
    prefix = escape(source.prefix).replace(" ", "&nbsp;")
    return PdfParagraph(prefix + "".join(_markup(run) for run in source.runs), style)


def _paragraphs(sources: list[Paragraph], style: ParagraphStyle) -> list[Flowable]:
    return [_paragraph(source, style) for source in sources]


def _text(value: str, style: ParagraphStyle) -> PdfParagraph:
    return PdfParagraph(escape(value).replace("\n", "<br/>"), style)


def _grid(header: list[str], rows: list[list[object]], widths: list[float]) -> Table:
    """A table with the brand-coloured header row repeated on every page."""
    table = Table(
        [[_text(name, HEADER_CELL) for name in header], *rows],
        colWidths=widths,
        repeatRows=1,
        splitInRow=1,  # a row taller than the page continues on the next one
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), _color("primary")),
                ("GRID", (0, 0), (-1, -1), 0.5, _color("border")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def build_pdf(source: ExportDocument) -> bytes:
    _code_font()
    page_size = landscape(A4) if len(source.columns) > PORTRAIT_MAX_COLUMNS else A4
    usable = page_size[0] - 2 * MARGIN

    def decorate(canvas: Canvas, doc: SimpleDocTemplate) -> None:
        """Every page: which version and whether it's approved, and the page number."""
        canvas.saveState()
        top = page_size[1] - MARGIN / 2
        canvas.setFont(FONT, 8)
        canvas.setFillColor(_color("muted"))
        canvas.drawString(MARGIN, top, source.label)
        canvas.drawRightString(page_size[0] - MARGIN, MARGIN / 2, f"Page {doc.page}")
        if source.marker:
            canvas.setFont(f"{FONT}-Bold", 8)
            canvas.setFillColor(_color("danger"))
            canvas.drawRightString(page_size[0] - MARGIN, top, source.marker)
        canvas.restoreState()

    story: list[Flowable] = [_text(source.label, TITLE), _text(source.title, SUBTITLE)]
    if source.marker:
        story.append(_text(source.marker, MARKER))
    details = Table(
        [[_text(name, DETAIL_NAME), _text(value, DETAIL_VALUE)] for name, value in source.details],
        colWidths=[4 * cm, usable - 4 * cm],
    )
    details.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(details)

    story.append(_text("Source datasets", HEADING))
    story.append(
        _grid(
            ["Name", "Model", "Description"],
            [[_text(value, CELL) for value in values] for values in source.sources],
            [usable * share for share in (0.2, 0.15, 0.65)],
        )
    )

    if source.text_before:
        story += [Spacer(0, 10), *_paragraphs(source.text_before, BODY)]

    story.append(_text("Specification", HEADING))
    # Column widths keep the app's proportions, scaled to the page
    total = sum(column.width for column in source.columns) or 1
    room = usable - ROW_NUMBER_WIDTH
    story.append(
        _grid(
            ["#", *(column.name for column in source.columns)],
            [
                [_text(str(number), CELL), *(_paragraphs(cell, CELL) for cell in values)]
                for number, values in enumerate(source.rows, start=1)
            ],
            [ROW_NUMBER_WIDTH] + [room * column.width / total for column in source.columns],
        )
    )

    if source.text_after:
        story += [Spacer(0, 10), *_paragraphs(source.text_after, BODY)]

    buffer = BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=source.label,
        subject=source.title,
    ).build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
