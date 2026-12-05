"""iron_rich on recipes, for the Iron-rich food rule

Revision ID: a1b7d5e2f041
Revises: 9e6a4c1d7f30
Create Date: 2026-12-04 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1b7d5e2f041"
down_revision: str | Sequence[str] | None = "9e6a4c1d7f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # False until the next sync works it out (ADR-0020 rule 9), so the filter
    # shows nothing rather than a wrong answer in between.
    op.add_column(
        "recipes",
        sa.Column(
            "iron_rich", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("recipes", "iron_rich")
