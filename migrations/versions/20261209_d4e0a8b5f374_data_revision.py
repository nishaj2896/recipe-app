"""the commit the data was last synced from (ADR-0028 rule 7)

Revision ID: d4e0a8b5f374
Revises: c3d9f7a4e263
Create Date: 2026-12-09 13:58:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e0a8b5f374"
down_revision: str | Sequence[str] | None = "c3d9f7a4e263"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "catalog_state", sa.Column("data_revision", sa.String(length=40), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_catalog_state_data_revision_sha"),
        "catalog_state",
        "data_revision ~ '^[0-9a-f]{40}$'",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_catalog_state_data_revision_sha"), "catalog_state", type_="check"
    )
    op.drop_column("catalog_state", "data_revision")
