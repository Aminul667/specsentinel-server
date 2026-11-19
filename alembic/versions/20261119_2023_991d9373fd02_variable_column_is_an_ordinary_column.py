"""variable column is an ordinary column

"Variable" used to be a fixed first column that wasn't stored; now only "#" (row numbers)
is fixed and Variable is an ordinary, stored column. Tables saved before that get it back
as their first column (mandatory, unlocked) unless they already have one. Downgrading
removes it again (and its values, once rows exist).

Revision ID: 991d9373fd02
Revises: aa079d275eac
Create Date: 2026-11-19 20:23:27.329743
"""

import json
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "991d9373fd02"
down_revision: str | None = "aa079d275eac"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VARIABLE = "Variable"


def _versions_with_columns() -> list[tuple[uuid.UUID, dict[str, object]]]:
    rows = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT id, content FROM spec_versions "
                "WHERE jsonb_array_length(coalesce(content->'columns', '[]'::jsonb)) > 0"
            )
        )
        .all()
    )
    return [(row[0], row[1]) for row in rows]


def _save(version_id: uuid.UUID, content: dict[str, object]) -> None:
    op.get_bind().execute(
        sa.text("UPDATE spec_versions SET content = CAST(:content AS jsonb) WHERE id = :id"),
        {"content": json.dumps(content), "id": version_id},
    )


def upgrade() -> None:
    for version_id, content in _versions_with_columns():
        columns = content["columns"]
        assert isinstance(columns, list)
        if any(str(column["name"]).casefold() == VARIABLE.casefold() for column in columns):
            continue
        variable = {"id": uuid.uuid4().hex[:12], "name": VARIABLE, "required": True, "locked": False}
        _save(version_id, {**content, "columns": [variable, *columns]})


def downgrade() -> None:
    for version_id, content in _versions_with_columns():
        columns = content["columns"]
        assert isinstance(columns, list)
        kept = [column for column in columns if column["name"] != VARIABLE]
        _save(version_id, {**content, "columns": kept})
