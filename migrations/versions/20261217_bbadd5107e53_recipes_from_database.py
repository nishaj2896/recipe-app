"""recipes live in the database (ADR-0028 phase 3a, the flip)

Revision ID: bbadd5107e53
Revises: 8939292df1b4
Create Date: 2026-12-17 04:00:00.000000

Sets catalog_state.recipes_source to 'database'. From then on:
- publish_changeset() accepts publishes (it refuses while the source is 'git');
- `db sync` reads the published recipes instead of data/recipes and only
  recomputes their rows (rule 2a), and writes no recipe version;
- `db check` compares only the catalog files with the database.

A database with no catalog_state row yet (a fresh one, as in tests and local
development) is left alone: its first sync loads data/ as before.

Downgrade sets the source back to 'git'. Do that only after importing the
mirror (stovekin-recipes) back into data/recipes, or the next sync puts the
recipes back to what data/ holds (the ADR's rollback for phase 3a).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "bbadd5107e53"
down_revision: str | Sequence[str] | None = "8939292df1b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE catalog_state SET recipes_source = 'database'")


def downgrade() -> None:
    op.execute("UPDATE catalog_state SET recipes_source = 'git'")
