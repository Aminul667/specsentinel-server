"""programming: replace the bold preset colours

The ten bold presets (lagoon … magenta) were replaced by ten others; rows and groups that use
one get the closest new colour. No way back: the old names are gone from the API.

Revision ID: 4808d4e29a9d
Revises: 3226cc80bb93
Create Date: 2026-11-28 10:42:56.536411
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "4808d4e29a9d"
down_revision: str | None = "3226cc80bb93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Removed preset -> the closest new one
CLOSEST = {
    "lagoon": "seagreen",
    "ocean": "cerulean",
    "denim": "denim",
    "cobalt": "azure",
    "navy": "denim",
    "royal": "azure",
    "amethyst": "denim",
    "grape": "maroon",
    "orchid": "maroon",
    "magenta": "maroon",
}


def upgrade() -> None:
    for table in ("row_marks", "row_groups"):
        for old, new in CLOSEST.items():
            if old != new:
                op.execute(
                    sa.text(f"UPDATE {table} SET color = :new WHERE color = :old").bindparams(
                        old=old, new=new
                    )
                )


def downgrade() -> None:
    pass  # the old colours can't be told apart again
