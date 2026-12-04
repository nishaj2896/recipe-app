"""at most one protein badge and one fibre badge per recipe

Revision ID: 8d5f3b0c6e29
Revises: 7c4e2a9b5d18
Create Date: 2026-12-03 22:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "8d5f3b0c6e29"
down_revision: str | Sequence[str] | None = "7c4e2a9b5d18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The sync never writes both badges of a nutrient (ADR-0020 rule 6), so
    # rows already stored pass.
    op.create_check_constraint(
        op.f("ck_recipes_nutrition_badges_one_each"),
        "recipes",
        "NOT nutrition_badges @> ARRAY['high-protein', 'source-of-protein']::text[]"
        " AND NOT nutrition_badges @> ARRAY['high-fibre', 'source-of-fibre']::text[]",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_recipes_nutrition_badges_one_each"), "recipes", type_="check"
    )
