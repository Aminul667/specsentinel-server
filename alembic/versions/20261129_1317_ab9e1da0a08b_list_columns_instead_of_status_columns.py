"""list columns instead of status columns

Content schema 3 -> 4: a column of type "status" becomes "list" (its values stay in
`options`; `values_from` defaults to its own values). Back to 3: "list" columns with their
own values become "status" again; those linked elsewhere become text columns (their cells
keep their text).

Revision ID: ab9e1da0a08b
Revises: b756eae65c43
Create Date: 2026-11-29 13:17:51.789419
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "ab9e1da0a08b"
down_revision: str | None = "b756eae65c43"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rewrite(
    schema_from: int, schema_to: int, change: Callable[[dict[str, Any]], None]
) -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, content FROM spec_versions WHERE schema_version = :version"),
        {"version": schema_from},
    ).all()
    for version_id, content in rows:
        for column in content.get("columns", []):
            change(column)
        bind.execute(
            sa.text(
                "UPDATE spec_versions SET content = CAST(:content AS jsonb), "
                "schema_version = :version WHERE id = :id"
            ),
            {"content": json.dumps(content), "version": schema_to, "id": version_id},
        )


def _to_list(column: dict[str, Any]) -> None:
    if column.get("type") == "status":
        column["type"] = "list"


def _to_status(column: dict[str, Any]) -> None:
    linked = column.pop("values_from", "own") != "own"
    column.pop("values_column", None)
    if column.get("type") == "list":
        column["type"] = "text" if linked else "status"


def upgrade() -> None:
    _rewrite(3, 4, _to_list)


def downgrade() -> None:
    _rewrite(4, 3, _to_status)
