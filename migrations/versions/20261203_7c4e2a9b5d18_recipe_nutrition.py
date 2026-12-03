"""a recipe's nutrition per serving and its badges

Revision ID: 7c4e2a9b5d18
Revises: 6e1b8f3a5c72
Create Date: 2026-12-03 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7c4e2a9b5d18"
down_revision: str | Sequence[str] | None = "6e1b8f3a5c72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GRAMS = ("protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g")
BADGES = "'high-protein', 'source-of-protein', 'high-fibre', 'source-of-fibre'"


def upgrade() -> None:
    # NULL until `recipe-app db sync` writes them (ADR-0020 rule 5); the API
    # serves `nutrition: null` for a recipe until then.
    op.add_column("recipes", sa.Column("kcal", sa.Integer(), nullable=True))
    for name in GRAMS:
        op.add_column("recipes", sa.Column(name, sa.Numeric(6, 1), nullable=True))
    op.add_column(
        "recipes",
        sa.Column(
            "nutrition_badges",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_recipes_nutrition_all_or_none"),
        "recipes",
        " AND ".join(f"(kcal IS NULL) = ({name} IS NULL)" for name in GRAMS),
    )
    op.create_check_constraint(
        op.f("ck_recipes_nutrition_not_negative"),
        "recipes",
        " AND ".join(f"{name} >= 0" for name in ("kcal", *GRAMS)),
    )
    op.create_check_constraint(
        op.f("ck_recipes_nutrition_badges_known"),
        "recipes",
        f"nutrition_badges <@ ARRAY[{BADGES}]::text[]"
        " AND cardinality(nutrition_badges) <= 2",
    )


def downgrade() -> None:
    for name in (
        "nutrition_badges_known",
        "nutrition_not_negative",
        "nutrition_all_or_none",
    ):
        op.drop_constraint(op.f(f"ck_recipes_{name}"), "recipes", type_="check")
    for column in ("nutrition_badges", *reversed(GRAMS), "kcal"):
        op.drop_column("recipes", column)
