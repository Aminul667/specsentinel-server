"""specs: name and first version number instead of the dataset type

A specification is now named freely (spec-1001) and says its first version's number; its
versions are <name>-v<number>. Existing ones keep the name they had (SPEC-<study>-<type>), so
their versions' names don't change. The dataset type and the custom name are dropped.

Revision ID: b756eae65c43
Revises: 3d214d5c87f5
Create Date: 2026-11-29 11:17:49.698970
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b756eae65c43"
down_revision: str | None = "3d214d5c87f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("specs", sa.Column("name", sa.String(length=80), nullable=True))
    op.add_column(
        "specs", sa.Column("start_version", sa.Integer(), server_default="1", nullable=False)
    )
    # Existing specifications keep their name: SPEC-<study number>-<dataset type>
    op.execute(
        "UPDATE specs SET name = 'SPEC-' || studies.number || '-' || specs.dataset_type "
        "FROM studies WHERE studies.id = specs.study_id"
    )
    op.alter_column("specs", "name", nullable=False)
    op.drop_index(
        op.f("uq_specs_study_id_dataset_type"),
        table_name="specs",
        postgresql_where="(deleted_at IS NULL)",
    )
    op.drop_column("specs", "dataset_type")
    op.drop_column("specs", "custom_name")


def downgrade() -> None:
    op.add_column(
        "specs",
        sa.Column("custom_name", sa.VARCHAR(length=200), autoincrement=False, nullable=True),
    )
    op.add_column(
        "specs",
        sa.Column("dataset_type", sa.VARCHAR(length=8), autoincrement=False, nullable=True),
    )
    # Names that ended in a known type get it back; anything else becomes "other"
    op.execute(
        "UPDATE specs SET dataset_type = CASE "
        "WHEN name ~ '-PKPD$' THEN 'PKPD' WHEN name ~ '-PPK$' THEN 'PPK' "
        "WHEN name ~ '-ER$' THEN 'ER' ELSE 'OTH' END"
    )
    op.alter_column("specs", "dataset_type", nullable=False)
    op.create_index(
        op.f("uq_specs_study_id_dataset_type"),
        "specs",
        ["study_id", "dataset_type"],
        unique=True,
        postgresql_where="(deleted_at IS NULL)",
    )
    op.drop_column("specs", "start_version")
    op.drop_column("specs", "name")
