"""source datasets have a model instead of a domain

Content schema 1 -> 2: each source dataset in `content.basics.sources` loses `domain` and
gains `model` (ADaM for AD* domains, SDTM for any other domain, none when it had none).
Downgrading turns the model back into an empty domain.

Revision ID: 2d059c5d428f
Revises: dea921764a30
Create Date: 2026-11-19 19:01:00.993196
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "2d059c5d428f"
down_revision: str | None = "dea921764a30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rewrite_sources(
    schema_from: int, schema_to: int, change: Callable[[dict[str, Any]], dict[str, Any]]
) -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, content FROM spec_versions WHERE schema_version = :version"),
        {"version": schema_from},
    ).all()
    for version_id, content in rows:
        basics = content.get("basics")
        if basics:
            basics["sources"] = [change(source) for source in basics.get("sources", [])]
        bind.execute(
            sa.text(
                "UPDATE spec_versions SET content = CAST(:content AS jsonb), "
                "schema_version = :version WHERE id = :id"
            ),
            {"content": json.dumps(content), "version": schema_to, "id": version_id},
        )


def _domain_to_model(source: dict[str, Any]) -> dict[str, Any]:
    domain = source.pop("domain", None)
    model = None if not domain else "ADaM" if str(domain).upper().startswith("AD") else "SDTM"
    return {**source, "model": model}


def _model_to_domain(source: dict[str, Any]) -> dict[str, Any]:
    source.pop("model", None)
    return {**source, "domain": None}


def upgrade() -> None:
    _rewrite_sources(1, 2, _domain_to_model)


def downgrade() -> None:
    _rewrite_sources(2, 1, _model_to_domain)
