"""Specification versions, step by step: output dataset, then sources. Needs Postgres."""

import json
import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.specs import service as specs_service
from app.shared.enums import MemberRole
from tests.conftest import UserFactory, login
from tests.modules.projects.test_projects import create_tree, signed_in

OUTPUT: dict[str, Any] = {
    "datasetName": " bx100_1001_ppk ",
    "datasetLabel": "PopPK analysis dataset",
    "datasetFormat": "CSV",
    "sortKeys": ["id", "Time", "EVID"],
}
SOURCES: list[dict[str, Any]] = [
    {"name": "ADSL", "model": "adam", "description": "Subject-level analysis dataset"},
    {"name": "PC", "model": "SDTM"},
    {"name": "dose_log", "model": "", "description": ""},
]


async def test_version_is_built_step_by_step(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com", name="Ann Analyst")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]

    # Step 1 creates the v1 draft
    response = await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    assert response.status_code == 201
    version = response.json()
    assert version["label"] == "SPEC-1001-PPK-v1"
    assert version["status"] == "draft"
    assert version["revision"] == 0
    assert version["createdBy"] == "Ann Analyst"
    assert "edit" in version["permissions"]
    assert version["output"]["datasetName"] == "bx100_1001_ppk"  # trimmed
    assert version["output"]["sortKeys"] == ["ID", "TIME", "EVID"]  # upper case, order kept
    assert version["sources"] == []
    assert version["spec"]["versionLabel"] == "SPEC-1001-PPK-v1"

    # Step 2 saves the sources
    response = await client.put(
        f"/v1/specs/{spec['id']}/versions/1/sources", json={"sources": SOURCES, "revision": 0}
    )
    assert response.status_code == 200
    version = response.json()
    assert version["revision"] == 1
    assert [(s["name"], s["model"]) for s in version["sources"]] == [
        ("ADSL", "ADaM"),  # standard spelling
        ("PC", "SDTM"),
        ("dose_log", None),  # "" means none
    ]

    detail = (await client.get(f"/v1/specs/{spec['id']}")).json()
    assert detail["currentVersion"] == 1
    assert detail["currentStatus"] == "draft"
    [row] = detail["versions"]
    assert (row["label"], row["datasetName"], row["datasetFormat"], row["sourceCount"]) == (
        "SPEC-1001-PPK-v1",
        "bx100_1001_ppk",
        "CSV",
        3,
    )
    # v1 is still a draft, so v2 can't start yet
    assert detail["newVersionBlocked"] == (
        "SPEC-1001-PPK-v1 is still a draft. A new version can start once it's approved."
    )
    assert (await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)).status_code == 409

    read = (await client.get(f"/v1/specs/{spec['id']}/versions/1")).json()
    assert read["output"] == version["output"]
    assert read["sources"] == version["sources"]
    assert (await client.get(f"/v1/specs/{spec['id']}/versions/2")).status_code == 404


async def test_invalid_steps_are_rejected(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    url = f"/v1/specs/{spec['id']}/versions"

    output_cases: list[tuple[dict[str, Any], str]] = [
        ({"datasetName": ""}, "datasetName"),
        ({"datasetName": "has space"}, "datasetName"),
        ({"datasetFormat": " "}, "datasetFormat"),
        ({"sortKeys": ["ID", "1TIME"]}, "sortKeys => 1"),
        ({"sortKeys": ["ID", "id"]}, "sortKeys"),
    ]
    for change, path in output_cases:
        response = await client.post(url, json={**OUTPUT, **change})
        assert response.status_code == 422, change
        paths = [source["path"] for source in response.json()["errorSources"]]
        assert any(p.startswith(path) for p in paths), (change, paths)
    assert (await client.get(f"/v1/specs/{spec['id']}")).json()["versions"] == []

    await client.post(url, json=OUTPUT)
    source_cases: list[tuple[list[dict[str, Any]], str]] = [
        ([], "sources"),  # at least one
        ([{"name": "pc"}, {"name": "PC"}], "sources"),
        ([{"name": ""}], "sources => 0 => name"),
    ]
    for sources, path in source_cases:
        response = await client.put(f"{url}/1/sources", json={"sources": sources, "revision": 0})
        assert response.status_code == 422, sources
        paths = [source["path"] for source in response.json()["errorSources"]]
        assert any(p.startswith(path) for p in paths), (sources, paths)


async def test_saves_check_the_revision(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    url = f"/v1/specs/{spec['id']}/versions/1"

    response = await client.put(
        f"{url}/output", json={"output": {**OUTPUT, "datasetFormat": "XPT"}, "revision": 0}
    )
    assert response.status_code == 200
    assert response.json()["revision"] == 1
    assert response.json()["output"]["datasetFormat"] == "XPT"

    # A save based on the old revision would overwrite someone else's change
    response = await client.put(f"{url}/sources", json={"sources": SOURCES, "revision": 0})
    assert response.status_code == 409
    assert "Reload" in response.json()["message"]


async def test_viewers_cannot_create_or_edit_versions(
    client: httpx.AsyncClient, make_user: UserFactory, db: AsyncSession
) -> None:
    ann = await make_user("ann@example.com")
    ben = await make_user("ben@example.com")
    await login(client, "ann@example.com")
    tree = await create_tree(client)
    ppk, er = tree["ppk"], tree["er"]
    await client.post(f"/v1/specs/{ppk['id']}/versions", json=OUTPUT)
    for spec in (ppk, er):
        await specs_service.add_member(db, uuid.UUID(spec["id"]), ben.id, MemberRole.VIEWER, ann.id)
    await db.commit()

    async with signed_in("ben@example.com") as other:
        version = (await other.get(f"/v1/specs/{ppk['id']}/versions/1")).json()
        assert "edit" not in version["permissions"]
        response = await other.put(
            f"/v1/specs/{ppk['id']}/versions/1/sources", json={"sources": SOURCES, "revision": 0}
        )
        assert response.status_code == 403
        response = await other.post(f"/v1/specs/{er['id']}/versions", json=OUTPUT)
        assert response.status_code == 403


async def test_columns_are_saved_in_order_with_stable_ids(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    url = f"/v1/specs/{spec['id']}/versions/1/columns"

    columns = [{"name": " Label "}, {"name": "Units"}]
    response = await client.put(url, json={"columns": columns, "revision": 0})
    assert response.status_code == 200
    version = response.json()
    assert [c["name"] for c in version["columns"]] == ["Label", "Units"]
    assert version["columnCount"] == 2
    label, units = version["columns"]
    assert label["id"]
    assert units["id"] != label["id"]

    # Rename and move: ids are kept, so values stored per column later survive
    changed = [units, {**label, "name": "Variable label"}]
    response = await client.put(url, json={"columns": changed, "revision": 1})
    assert [(c["id"], c["name"]) for c in response.json()["columns"]] == [
        (units["id"], "Units"),
        (label["id"], "Variable label"),
    ]

    bad_cases: list[list[dict[str, Any]]] = [
        [{"name": "#"}],  # the row-number column
        [{"name": "Units"}, {"name": "units"}],
        [{"name": ""}],
        [{"id": "Not-Valid", "name": "X"}],
    ]
    for bad in bad_cases:
        response = await client.put(url, json={"columns": bad, "revision": 2})
        assert response.status_code == 422, bad


async def test_locked_columns_are_frozen_on_the_left(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    url = f"/v1/specs/{spec['id']}/versions/1/columns"
    names = ["Variable", "Label", "Units", "Comments"]
    columns = [{"name": name} for name in names]
    columns = (await client.put(url, json={"columns": columns, "revision": 0})).json()["columns"]
    variable, label, units, comments = columns

    # Locked columns must be the first ones
    response = await client.put(
        url, json={"columns": [variable, label, units, {**comments, "locked": True}], "revision": 1}
    )
    assert response.status_code == 422

    # Lock Label (and so Variable); a new column goes at the end
    locked = [{**variable, "locked": True}, {**label, "locked": True}, units, comments]
    assert (await client.put(url, json={"columns": locked, "revision": 1})).status_code == 200
    added = [*locked, {"name": "Source"}]
    response = await client.put(url, json={"columns": added, "revision": 2})
    assert response.status_code == 200
    assert [c["name"] for c in response.json()["columns"]] == [
        "Variable",
        "Label",
        "Units",
        "Comments",
        "Source",
    ]
    source = response.json()["columns"][4]

    # Renaming a locked column is fine; moving or deleting it isn't
    renamed = [locked[0], {**locked[1], "name": "Variable label"}, units, comments, source]
    assert (await client.put(url, json={"columns": renamed, "revision": 3})).status_code == 200
    swapped = [renamed[1], renamed[0], units, comments, source]
    response = await client.put(url, json={"columns": swapped, "revision": 4})
    assert response.status_code == 422
    assert response.json()["message"] == "The column Variable is locked in its place."
    response = await client.put(url, json={"columns": renamed[1:], "revision": 4})
    assert response.status_code == 422

    # Unlocked again, it can go
    unlocked = [{**renamed[0], "locked": False}, {**renamed[1], "locked": False}, *renamed[2:]]
    response = await client.put(url, json={"columns": unlocked, "revision": 4})
    assert response.status_code == 200
    response = await client.put(url, json={"columns": unlocked[1:], "revision": 5})
    assert response.status_code == 200


async def test_rows_are_edited_cell_by_cell(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    url = f"/v1/specs/{spec['id']}/versions/1"

    # Rows need columns first
    assert (await client.post(f"{url}/rows", json={})).status_code == 409
    names = ["Variable", "Label", "Units"]
    columns = [{"name": name} for name in names]
    version = (await client.put(f"{url}/columns", json={"columns": columns, "revision": 0})).json()
    variable, label, units = (column["id"] for column in version["columns"])

    first = (await client.post(f"{url}/rows", json={})).json()["rows"][0]
    assert first["values"] == {}
    # Cells are set one at a time; other cells are kept; "" empties one
    await client.patch(f"{url}/rows/{first['id']}", json={"values": {variable: "DV"}})
    version = (
        await client.patch(
            f"{url}/rows/{first['id']}",
            json={"values": {label: "Dependent variable", units: "ng/mL"}},
        )
    ).json()
    assert version["rows"][0]["values"] == {
        variable: "DV",
        label: "Dependent variable",
        units: "ng/mL",
    }
    version = (await client.patch(f"{url}/rows/{first['id']}", json={"values": {units: ""}})).json()
    assert version["rows"][0]["values"] == {variable: "DV", label: "Dependent variable"}
    assert version["rowCount"] == 1

    # Duplicate (inserted first), move, delete
    version = (
        await client.post(f"{url}/rows", json={"copyFrom": first["id"], "position": 0})
    ).json()
    copy = version["rows"][0]
    assert copy["id"] != first["id"]
    assert copy["values"] == version["rows"][1]["values"]
    version = (await client.post(f"{url}/rows/{copy['id']}/move", json={"position": 5})).json()
    assert [row["id"] for row in version["rows"]] == [first["id"], copy["id"]]
    version = (await client.delete(f"{url}/rows/{copy['id']}")).json()
    assert [row["id"] for row in version["rows"]] == [first["id"]]
    assert (await client.delete(f"{url}/rows/{copy['id']}")).status_code == 404

    # Only existing columns take values
    response = await client.patch(f"{url}/rows/{first['id']}", json={"values": {"nope": "x"}})
    assert response.status_code == 422

    # Deleting a column removes its values
    keep = [column for column in version["columns"] if column["id"] != label]
    version = (
        await client.put(f"{url}/columns", json={"columns": keep, "revision": version["revision"]})
    ).json()
    assert version["rows"][0]["values"] == {variable: "DV"}


async def test_status_columns_list_their_values(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    url = f"/v1/specs/{spec['id']}/versions/1/columns"

    # New columns are text
    version = (await client.put(url, json={"columns": [{"name": "Check"}], "revision": 0})).json()
    check = version["columns"][0]
    assert (check["type"], check["options"]) == ("text", [])

    status = {**check, "type": "status", "options": [" Draft ", "Done"]}
    version = (await client.put(url, json={"columns": [status], "revision": 1})).json()
    assert (version["columns"][0]["type"], version["columns"][0]["options"]) == (
        "status",
        ["Draft", "Done"],
    )

    bad_cases: list[dict[str, Any]] = [
        {**check, "type": "status", "options": []},  # needs values
        {**check, "type": "status", "options": ["Done", "done"]},  # no repeats
        {**check, "type": "text", "options": ["Done"]},  # only status has values
        {**check, "type": "number"},  # not a type
    ]
    for bad in bad_cases:
        response = await client.put(url, json={"columns": [bad], "revision": 2})
        assert response.status_code == 422, bad


async def test_rich_text_cells(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    url = f"/v1/specs/{spec['id']}/versions/1"
    version = (
        await client.put(
            f"{url}/columns", json={"columns": [{"name": "Derivation"}], "revision": 0}
        )
    ).json()
    column = version["columns"][0]
    row = (await client.post(f"{url}/rows", json={})).json()["rows"][0]
    version = (
        await client.patch(
            f"{url}/rows/{row['id']}", json={"values": {column["id"]: "Line one\nLine two"}}
        )
    ).json()

    # Text -> rich text: each line becomes a paragraph (row and cell saves count as revisions)
    rich_column = {**column, "type": "rich_text"}
    version = (
        await client.put(
            f"{url}/columns", json={"columns": [rich_column], "revision": version["revision"]}
        )
    ).json()
    doc = json.loads(version["rows"][0]["values"][column["id"]])
    assert [p["content"][0]["text"] for p in doc["content"]] == ["Line one", "Line two"]

    # Allowed formatting is kept; unknown attributes are dropped
    formatted = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "attrs": {"style": "color:red"},
                "content": [
                    {"type": "text", "text": "DV", "marks": [{"type": "code"}, {"type": "bold"}]},
                    {"type": "text", "text": " in ng/mL"},
                ],
            },
            {
                "type": "bulletList",
                "content": [
                    {
                        "type": "listItem",
                        "content": [
                            {"type": "paragraph", "content": [{"type": "text", "text": "BLQ = 0"}]}
                        ],
                    }
                ],
            },
        ],
    }
    version = (
        await client.patch(
            f"{url}/rows/{row['id']}", json={"values": {column["id"]: json.dumps(formatted)}}
        )
    ).json()
    saved = json.loads(version["rows"][0]["values"][column["id"]])
    assert "attrs" not in saved["content"][0]
    assert saved["content"][0]["content"][0]["marks"] == [{"type": "code"}, {"type": "bold"}]

    # Anything the editor doesn't offer is refused
    for bad in [
        {"type": "doc", "content": [{"type": "image", "attrs": {"src": "x"}}]},
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": "x", "marks": [{"type": "link"}]}],
                }
            ],
        },
        "not json",
    ]:
        value = bad if isinstance(bad, str) else json.dumps(bad)
        response = await client.patch(
            f"{url}/rows/{row['id']}", json={"values": {column["id"]: value}}
        )
        assert response.status_code == 422, bad

    # Rich text -> text: the formatting goes, the text stays
    version = (
        await client.put(
            f"{url}/columns",
            json={"columns": [{**column, "type": "text"}], "revision": version["revision"]},
        )
    ).json()
    assert version["rows"][0]["values"][column["id"]] == "DV in ng/mL\n- BLQ = 0"


async def test_text_before_and_after_the_table(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    version = (await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)).json()
    assert (version["textBefore"], version["textAfter"]) == ("", "")
    url = f"/v1/specs/{spec['id']}/versions/1/texts"
    intro = {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Intro"}]}],
    }

    # Only the text sent changes
    version = (await client.put(url, json={"textBefore": json.dumps(intro)})).json()
    assert json.loads(version["textBefore"]) == intro
    assert version["textAfter"] == ""
    version = (await client.put(url, json={"textAfter": json.dumps(intro)})).json()
    assert version["textBefore"]
    assert version["textAfter"]

    # "" removes it; anything but allowed rich text is refused
    version = (await client.put(url, json={"textBefore": ""})).json()
    assert version["textBefore"] == ""
    response = await client.put(url, json={"textAfter": "<script>x</script>"})
    assert response.status_code == 422


async def test_column_widths(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    spec = (await create_tree(client))["ppk"]
    await client.post(f"/v1/specs/{spec['id']}/versions", json=OUTPUT)
    url = f"/v1/specs/{spec['id']}/versions/1/columns"

    version = (await client.put(url, json={"columns": [{"name": "Label"}], "revision": 0})).json()
    label = version["columns"][0]
    assert label["width"] is None  # automatic
    version = (
        await client.put(url, json={"columns": [{**label, "width": 240}], "revision": 1})
    ).json()
    assert version["columns"][0]["width"] == 240
    for width in (20, 5000):
        response = await client.put(
            url, json={"columns": [{**label, "width": width}], "revision": 2}
        )
        assert response.status_code == 422, width
