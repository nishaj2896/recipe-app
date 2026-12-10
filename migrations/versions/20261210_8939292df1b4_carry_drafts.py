"""carried drafts keep their authors (ADR-0028 phase 3a)

Revision ID: 8939292df1b4
Revises: eacd26aef1fc
Create Date: 2026-12-10 10:00:00.000000

A draft carried onto a newer published version (the admin's "Update to vN")
becomes a new version, so the people who wrote the old one would no longer
count as its authors. The admin records them on the carry's audit row
(action 'carry draft', detail "authors"), and publish_changeset() now counts
them too, so carrying a draft can never get round the four-eyes rule.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "8939292df1b4"
down_revision: str | Sequence[str] | None = "eacd26aef1fc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The function as the previous revision wrote it, read from that file so the
# two can't drift apart.
_spec = importlib.util.spec_from_file_location(
    "publish_eacd26aef1fc", Path(__file__).with_name("20261209_eacd26aef1fc_publish.py")
)
if _spec is None or _spec.loader is None:  # pragma: no cover
    raise RuntimeError("the publish migration file is missing")
_previous = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_previous)
PREVIOUS = _previous.PUBLISH_CHANGESET.replace(
    "CREATE FUNCTION publish_changeset",
    "CREATE OR REPLACE FUNCTION publish_changeset",
    1,
)

OLD_AUTHORS = """           AND a.action IN ('start draft', 'save draft')
    ) AS everyone;"""
NEW_AUTHORS = """           AND a.action IN ('start draft', 'save draft')
        UNION SELECT jsonb_array_elements_text(a.detail -> 'authors')
          FROM audit_log a
          JOIN changeset_versions m
            ON a.entity_id = m.recipe_id::text AND a.version = m.version
         WHERE m.changeset_id = cs.id AND a.entity = 'recipe'
           AND a.action = 'carry draft'
           AND jsonb_typeof(a.detail -> 'authors') = 'array'
    ) AS everyone;"""

if PREVIOUS.count(OLD_AUTHORS) != 1:  # pragma: no cover - guards the edit
    raise RuntimeError("publish_changeset() no longer has the expected authors query")
CARRIED = PREVIOUS.replace(OLD_AUTHORS, NEW_AUTHORS)


def upgrade() -> None:
    # CREATE OR REPLACE keeps the owner and the EXECUTE grant.
    op.execute(CARRIED)


def downgrade() -> None:
    op.execute(PREVIOUS)
