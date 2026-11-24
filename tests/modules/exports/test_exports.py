"""Exporting a version as Excel, Word and PDF. Needs Postgres."""

import json
import uuid
from io import BytesIO
from typing import Any

import httpx
from docx import Document
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.exports.models import SpecExport
from app.modules.specs import service as specs_service
from app.shared.enums import MemberRole
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree, signed_in
from tests.modules.projects.test_spec_versions import OUTPUT, SOURCES, approve_latest

# "CL" with a subscript "i", then a bullet list
RICH = json.dumps(
    {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": "CL", "marks": [{"type": "bold"}]},
                    {"type": "text", "text": "i", "marks": [{"type": "subscript"}]},
                ],
            },
            {
                "type": "bulletList",
                "content": [
                    {
                        "type": "listItem",
                        "content": [
                            {
                                "type": "paragraph",
                                "content": [{"type": "text", "text": "Per subject"}],
                            }
                        ],
                    }
                ],
            },
        ],
    }
)


async def make_version(client: httpx.AsyncClient) -> tuple[dict[str, Any], str]:
    """SPEC-1001-PPK v1 with two columns (one rich text, locked) and one row."""
    spec = (await create_tree(client))["ppk"]
    url = f"/v1/specs/{spec['id']}/versions"
    await client.post(url, json=OUTPUT)
    await client.put(f"{url}/1/sources", json={"sources": SOURCES, "revision": 0})
    columns = [
        {"name": "Variable", "locked": True},
        {"name": "Derivation", "type": "rich_text", "width": 420},
    ]
    version = (
        await client.put(f"{url}/1/columns", json={"columns": columns, "columnsRevision": 0})
    ).json()
    variable, derivation = (column["id"] for column in version["columns"])
    await client.post(f"{url}/1/rows", json={"values": {variable: "CL", derivation: RICH}})
    await client.put(f"{url}/1/texts", json={"textAfter": RICH})
    return spec, f"{url}/1/export"


async def test_excel_export(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    await make_user("ann@example.com", name="Ann Analyst")
    await login(client, "ann@example.com")
    spec, url = await make_version(client)

    response = await client.get(url, params={"format": "xlsx"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="SPEC-1001-PPK-v1.xlsx"' in response.headers["content-disposition"]

    book = load_workbook(BytesIO(response.content), rich_text=True)
    assert book.sheetnames == ["Specification", "Sources", "Notes"]
    sheet = book["Specification"]
    cells = [[cell.value for cell in row] for row in sheet.iter_rows()]
    assert cells[0][0] == "SPEC-1001-PPK-v1"
    assert cells[2][0] == "DRAFT: not approved"  # not approved yet
    details = {row[0]: row[1] for row in cells if row[0] and row[1]}
    assert details["Dataset"] == "bx100_1001_ppk"
    assert details["Sort keys"] == "ID, TIME, EVID"
    assert str(details["Exported"]).endswith("by Ann Analyst")

    header = next(index for index, row in enumerate(cells) if row[0] == "#")
    assert cells[header][:3] == ["#", "Variable", "Derivation"]
    number, variable, derivation = cells[header + 1][:3]
    assert (number, variable) == (1, "CL")
    # Formatting is kept: bold "CL", subscript "i", then the list
    assert isinstance(derivation, CellRichText)
    blocks = [part for part in derivation if isinstance(part, TextBlock)]
    assert [(block.text, bool(block.font.b), block.font.vertAlign) for block in blocks] == [
        ("CL", True, None),
        ("i", False, "subscript"),
    ]
    assert str(derivation).endswith("\n• Per subject")
    # The header row and the locked column stay in view
    assert sheet.freeze_panes == f"C{header + 2}"

    sources = [[cell.value for cell in row] for row in book["Sources"].iter_rows()]
    assert sources[0] == ["Name", "Model", "Description"]
    assert sources[1] == ["ADSL", "ADaM", "Subject-level analysis dataset"]

    # Every export is recorded
    count = await db.scalar(select(func.count()).where(SpecExport.spec_id == uuid.UUID(spec["id"])))
    assert count == 1


async def test_word_export(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec, url = await make_version(client)

    doc = Document(BytesIO((await client.get(url, params={"format": "docx"})).content))
    # Marked on every page while not approved
    assert "DRAFT: not approved" in doc.sections[0].header.paragraphs[0].text
    spec_table = doc.tables[-1]
    assert [cell.text for cell in spec_table.rows[0].cells] == ["#", "Variable", "Derivation"]
    derivation = spec_table.rows[1].cells[2]
    runs = derivation.paragraphs[0].runs
    assert [(run.text, run.bold, run.font.subscript) for run in runs] == [
        ("CL", True, None),
        ("i", None, True),
    ]
    assert derivation.paragraphs[1].text == "• Per subject"
    assert any(p.text == "• Per subject" for p in doc.paragraphs)  # the text after the table

    # Approved: no marker
    await approve_latest(db, spec["id"], 1)
    doc = Document(BytesIO((await client.get(url, params={"format": "docx"})).content))
    assert "not approved" not in doc.sections[0].header.paragraphs[0].text


async def test_viewers_export_and_others_dont_see_it(
    client: httpx.AsyncClient, db: AsyncSession, make_user: UserFactory
) -> None:
    ann = await make_user("ann@example.com")
    ben = await make_user("ben@example.com")
    await make_user("eve@example.com")
    await login(client, "ann@example.com")
    spec, url = await make_version(client)
    await specs_service.add_member(db, uuid.UUID(spec["id"]), ben.id, MemberRole.VIEWER, ann.id)
    await db.commit()

    async with signed_in("ben@example.com") as viewer:
        assert (await viewer.get(url, params={"format": "xlsx"})).status_code == 200
    async with signed_in("eve@example.com") as stranger:
        assert (await stranger.get(url, params={"format": "xlsx"})).status_code == 404
    assert (await client.get(url, params={"format": "csv"})).status_code == 422


async def test_pdf_export(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    _spec, url = await make_version(client)
    # A value beyond Latin-1, and one taller than a page (it continues on the next)
    version = (await client.get(url.removesuffix("/export"))).json()
    variable = version["columns"][0]["id"]
    tall = "\n".join(f"WT ≥ {n} kg" for n in range(120))
    await client.post(url.replace("/export", "/rows"), json={"values": {variable: tall}})

    response = await client.get(url, params={"format": "pdf"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert 'filename="SPEC-1001-PPK-v1.pdf"' in response.headers["content-disposition"]
    pdf = PdfReader(BytesIO(response.content))
    assert len(pdf.pages) > 1
    first = pdf.pages[0].extract_text()
    # Marked on every page while not approved; the table's header repeats
    for page in pdf.pages:
        assert "DRAFT: not approved" in page.extract_text()
    assert "SPEC-1001-PPK-v1" in first
    assert "Derivation" in pdf.pages[-1].extract_text()
    assert "WT ≥ 119 kg" in "".join(page.extract_text() for page in pdf.pages)
