"""columns have no mandatory flag

Columns are now just a name (plus their lock): the Mandatory/Optional setting is gone, so
its `required` key is removed from every saved column. Downgrading marks every column
optional (the old choice can't be recovered).

Revision ID: 8c42feb66944
Revises: f383c9b22a7a
Create Date: 2026-11-21 11:02:39.025210
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8c42feb66944"
down_revision: str | None = "f383c9b22a7a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rewrite_columns(required: bool | None) -> None:
    """Drop `required` from every column (None), or set it to `required`."""
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, content FROM spec_versions "
            "WHERE jsonb_array_length(coalesce(content->'columns', '[]'::jsonb)) > 0"
        )
    ).all()
    for version_id, content in rows:
        columns: list[dict[str, object]] = content["columns"]
        for column in columns:
            column.pop("required", None)
            if required is not None:
                column["required"] = required
        bind.execute(
            sa.text("UPDATE spec_versions SET content = CAST(:content AS jsonb) WHERE id = :id"),
            {"content": json.dumps(content), "id": version_id},
        )


def upgrade() -> None:
    _rewrite_columns(None)


def downgrade() -> None:
    _rewrite_columns(False)
