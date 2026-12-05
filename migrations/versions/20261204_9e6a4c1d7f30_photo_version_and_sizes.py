"""a recipe's photo by version and sizes, not by file and hash

Revision ID: 9e6a4c1d7f30
Revises: 8d5f3b0c6e29
Create Date: 2026-12-04 08:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# conv, not op.f: op only exists while a migration runs, and this name is
# built on import, which `alembic heads` and `alembic history` also do.
from sqlalchemy.sql.elements import conv

revision: str = "9e6a4c1d7f30"
down_revision: str | Sequence[str] | None = "8d5f3b0c6e29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALL_OR_NONE = conv("ck_recipes_image_all_or_none")


def upgrade() -> None:
    # ADR-0021 rule 4. The version is the first 12 hex of the old hash, so
    # rows already stored keep their photo URL until the next sync rewrites
    # them; every existing photo exists at 800 px.
    op.add_column("recipes", sa.Column("image_version", sa.String(12)))
    op.add_column(
        "recipes", sa.Column("image_sizes", postgresql.ARRAY(sa.SmallInteger()))
    )
    op.execute(
        "UPDATE recipes SET image_version = left(image_sha256, 12),"
        " image_sizes = ARRAY[800]::smallint[]"
        " WHERE image_sha256 IS NOT NULL"
    )
    op.drop_constraint(ALL_OR_NONE, "recipes", type_="check")
    op.drop_column("recipes", "image_sha256")
    op.drop_column("recipes", "image_file")
    op.create_check_constraint(
        ALL_OR_NONE,
        "recipes",
        "(image_version IS NULL) = (image_sizes IS NULL)"
        " AND (image_version IS NULL) = (image_alt IS NULL)",
    )


def downgrade() -> None:
    # The full hash is gone; the next sync of the older code writes it again.
    # Until then the old columns hold the recipe id and the 12-hex version
    # padded to 64, enough for the old URL's ?v=.
    op.drop_constraint(ALL_OR_NONE, "recipes", type_="check")
    op.add_column("recipes", sa.Column("image_file", sa.Text()))
    op.add_column("recipes", sa.Column("image_sha256", sa.String(64)))
    op.execute(
        "UPDATE recipes SET image_file = id::text || '.webp',"
        " image_sha256 = rpad(image_version, 64, '0')"
        " WHERE image_version IS NOT NULL"
    )
    op.drop_column("recipes", "image_sizes")
    op.drop_column("recipes", "image_version")
    op.create_check_constraint(
        ALL_OR_NONE,
        "recipes",
        "(image_file IS NULL) = (image_sha256 IS NULL)"
        " AND (image_file IS NULL) = (image_alt IS NULL)",
    )
