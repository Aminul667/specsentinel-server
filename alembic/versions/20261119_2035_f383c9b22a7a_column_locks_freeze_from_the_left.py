"""column locks freeze from the left

Locking a column used to lock it and the columns to its right (locked columns were the
last ones); now it freezes it and the columns to its left (locked columns are the first
ones). Old locks have no equivalent, so tables whose locks don't fit the new rule are
unlocked; their columns are otherwise unchanged. Downgrading leaves locks as they are.

Revision ID: f383c9b22a7a
Revises: 991d9373fd02
Create Date: 2026-11-19 20:35:30.862630
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f383c9b22a7a"
down_revision: str | None = "991d9373fd02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _locks_fit_new_rule(columns: list[dict[str, object]]) -> bool:
    """Locked columns, if any, are the first ones."""
    locks = [bool(column.get("locked")) for column in columns]
    first_unlocked = locks.index(False) if False in locks else len(locks)
    return not any(locks[first_unlocked:])


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, content FROM spec_versions "
            "WHERE jsonb_array_length(coalesce(content->'columns', '[]'::jsonb)) > 0"
        )
    ).all()
    for version_id, content in rows:
        columns: list[dict[str, object]] = content["columns"]
        if _locks_fit_new_rule(columns):
            continue
        content["columns"] = [{**column, "locked": False} for column in columns]
        bind.execute(
            sa.text("UPDATE spec_versions SET content = CAST(:content AS jsonb) WHERE id = :id"),
            {"content": json.dumps(content), "id": version_id},
        )


def downgrade() -> None:
    pass
