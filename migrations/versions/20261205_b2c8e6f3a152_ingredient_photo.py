"""an ingredient's photo, for the pantry's shelf tiles

Revision ID: b2c8e6f3a152
Revises: a1b7d5e2f041
Create Date: 2026-12-05 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# conv, not op.f: op only exists while a migration runs, and this name is
# built on import, which `alembic heads` and `alembic history` also do.
from sqlalchemy.sql.elements import conv

revision: str = "b2c8e6f3a152"
down_revision: str | Sequence[str] | None = "a1b7d5e2f041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALL_OR_NONE = conv("ck_ingredients_image_all_or_none")


def upgrade() -> None:
    # ADR-0021 rule 13: NULL (no photo) until the next sync writes them.
    op.add_column("ingredients", sa.Column("image_version", sa.String(12)))
    op.add_column(
        "ingredients", sa.Column("image_sizes", postgresql.ARRAY(sa.SmallInteger()))
    )
    op.add_column("ingredients", sa.Column("image_alt", sa.Text()))
    op.create_check_constraint(
        ALL_OR_NONE,
        "ingredients",
        "(image_version IS NULL) = (image_sizes IS NULL)"
        " AND (image_version IS NULL) = (image_alt IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(ALL_OR_NONE, "ingredients", type_="check")
    op.drop_column("ingredients", "image_alt")
    op.drop_column("ingredients", "image_sizes")
    op.drop_column("ingredients", "image_version")
