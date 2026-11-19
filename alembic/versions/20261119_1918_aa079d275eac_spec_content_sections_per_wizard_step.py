"""spec content sections per wizard step

Content schema 2 -> 3: `{"basics": {dataset fields..., "sources": [...]}}` becomes
`{"output": {dataset fields...}, "sources": [...]}`, one section per wizard step.
Lossless both ways.

Revision ID: aa079d275eac
Revises: 2d059c5d428f
Create Date: 2026-11-19 19:18:28.313472
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "aa079d275eac"
down_revision: str | None = "2d059c5d428f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rewrite(
    schema_from: int, schema_to: int, change: Callable[[dict[str, Any]], dict[str, Any]]
) -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, content FROM spec_versions WHERE schema_version = :version"),
        {"version": schema_from},
    ).all()
    for version_id, content in rows:
        bind.execute(
            sa.text(
                "UPDATE spec_versions SET content = CAST(:content AS jsonb), "
                "schema_version = :version WHERE id = :id"
            ),
            {"content": json.dumps(change(content)), "version": schema_to, "id": version_id},
        )


def _to_sections(content: dict[str, Any]) -> dict[str, Any]:
    basics = content.pop("basics", None)
    if not basics:
        return content
    sources = basics.pop("sources", [])
    return {**content, "output": basics, "sources": sources}


def _to_basics(content: dict[str, Any]) -> dict[str, Any]:
    output = content.pop("output", None)
    sources = content.pop("sources", [])
    if not output:
        return content
    return {**content, "basics": {**output, "sources": sources}}


def upgrade() -> None:
    _rewrite(2, 3, _to_sections)


def downgrade() -> None:
    _rewrite(3, 2, _to_basics)
