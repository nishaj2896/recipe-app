"""drafts and changesets (ADR-0028 phase 2, part 2)

Revision ID: ed79387e0954
Revises: d4e0a8b5f374
Create Date: 2026-12-09 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "ed79387e0954"
down_revision: str | Sequence[str] | None = "d4e0a8b5f374"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Phase 1's rule, plus one: a draft may only become in_review. Publishing
# (in_review to published) arrives with the publisher in phase 3a; until then
# nothing but `db sync`'s own inserts creates a published version.
VERSIONS_FROZEN = """
CREATE OR REPLACE FUNCTION versions_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION '% version % is % and can''t be deleted',
                TG_TABLE_NAME, OLD.version, OLD.status;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status <> 'draft' AND (
        NEW.document IS DISTINCT FROM OLD.document
        OR NEW.sha256 IS DISTINCT FROM OLD.sha256
        OR NEW.schema_version IS DISTINCT FROM OLD.schema_version
        OR NEW.version IS DISTINCT FROM OLD.version
        OR NEW.based_on IS DISTINCT FROM OLD.based_on
        OR NEW.author IS DISTINCT FROM OLD.author
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION '% version % is % and can''t be changed',
            TG_TABLE_NAME, OLD.version, OLD.status;
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
        (OLD.status = 'draft' AND NEW.status = 'in_review')
        OR (OLD.status = 'in_review' AND NEW.status IN ('published', 'rejected'))
        OR (OLD.status = 'published' AND NEW.status = 'superseded')
    ) THEN
        RAISE EXCEPTION '% version % is % and can''t be moved to %',
            TG_TABLE_NAME, OLD.version, OLD.status, NEW.status;
    END IF;
    IF OLD.published_at IS NOT NULL AND (
        NEW.published_at IS DISTINCT FROM OLD.published_at
        OR NEW.publisher IS DISTINCT FROM OLD.publisher
    ) THEN
        RAISE EXCEPTION '% version % was published and its publisher can''t be changed',
            TG_TABLE_NAME, OLD.version;
    END IF;
    RETURN NEW;
END
$$
"""

# Phase 1's body, for the downgrade.
VERSIONS_FROZEN_PHASE_1 = """
CREATE OR REPLACE FUNCTION versions_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION '% version % is % and can''t be deleted',
                TG_TABLE_NAME, OLD.version, OLD.status;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status <> 'draft' AND (
        NEW.document IS DISTINCT FROM OLD.document
        OR NEW.sha256 IS DISTINCT FROM OLD.sha256
        OR NEW.schema_version IS DISTINCT FROM OLD.schema_version
        OR NEW.version IS DISTINCT FROM OLD.version
        OR NEW.based_on IS DISTINCT FROM OLD.based_on
        OR NEW.author IS DISTINCT FROM OLD.author
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    ) THEN
        RAISE EXCEPTION '% version % is % and can''t be changed',
            TG_TABLE_NAME, OLD.version, OLD.status;
    END IF;
    IF OLD.status <> 'draft' AND NEW.status IS DISTINCT FROM OLD.status AND NOT (
        (OLD.status = 'in_review' AND NEW.status IN ('published', 'rejected'))
        OR (OLD.status = 'published' AND NEW.status = 'superseded')
    ) THEN
        RAISE EXCEPTION '% version % is % and can''t be moved to %',
            TG_TABLE_NAME, OLD.version, OLD.status, NEW.status;
    END IF;
    IF OLD.published_at IS NOT NULL AND (
        NEW.published_at IS DISTINCT FROM OLD.published_at
        OR NEW.publisher IS DISTINCT FROM OLD.publisher
    ) THEN
        RAISE EXCEPTION '% version % was published and its publisher can''t be changed',
            TG_TABLE_NAME, OLD.version;
    END IF;
    RETURN NEW;
END
$$
"""

# What the admin's login may do to a version, whatever its grants say: create
# drafts, edit them, submit them for review and withdraw them. It can never
# create or touch a published version, nor name a publisher (ADR-0028 rule 4).
# The role is checked by name so the rule holds even if a later grant is too
# wide; the name is fixed by ADR-0028 rule 5.
ADMIN_WRITES_DRAFTS = """
CREATE FUNCTION admin_writes_drafts() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_user <> 'recipe_admin' THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    IF TG_OP = 'INSERT' AND NEW.status <> 'draft' THEN
        RAISE EXCEPTION 'recipe_admin may only create drafts';
    END IF;
    -- A new draft is the next version, edited from the published one.
    IF TG_OP = 'INSERT' AND TG_TABLE_NAME = 'recipe_versions' THEN
        IF NEW.version IS DISTINCT FROM (
            SELECT max(version) + 1 FROM recipe_versions WHERE recipe_id = NEW.recipe_id
        ) THEN
            RAISE EXCEPTION 'a draft must be the next version of its recipe';
        END IF;
        IF NEW.based_on IS DISTINCT FROM (
            SELECT published_version FROM recipe_heads WHERE id = NEW.recipe_id
        ) THEN
            RAISE EXCEPTION 'a draft must be based on the published version';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' AND (
        OLD.status NOT IN ('draft', 'in_review')
        OR NEW.status NOT IN ('draft', 'in_review', 'rejected')
    ) THEN
        RAISE EXCEPTION 'recipe_admin may only change drafts and versions in review';
    END IF;
    IF TG_OP <> 'DELETE' AND (NEW.publisher IS NOT NULL OR NEW.published_at IS NOT NULL)
    THEN
        RAISE EXCEPTION 'recipe_admin may not publish';
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$
"""

# What the admin may do to a changeset: open it, submit it, withdraw it.
# Publishing is the publisher's step (phase 3a), and a withdrawn or published
# changeset is closed for good. A submitted changeset can't be reopened,
# because its versions are frozen in review; the writer withdraws it and starts
# a new one, as with a closed pull request.
ADMIN_CHANGESET_RULES = """
CREATE FUNCTION admin_changeset_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_user <> 'recipe_admin' THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'open' THEN
            RAISE EXCEPTION 'recipe_admin may only open a changeset';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status IN ('published', 'withdrawn') THEN
        RAISE EXCEPTION 'changeset % is % and can''t be changed', OLD.id, OLD.status;
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
        (OLD.status = 'open' AND NEW.status IN ('submitted', 'withdrawn'))
        OR (OLD.status = 'submitted' AND NEW.status = 'withdrawn')
    ) THEN
        RAISE EXCEPTION 'recipe_admin can''t move changeset % from % to %',
            OLD.id, OLD.status, NEW.status;
    END IF;
    RETURN NEW;
END
$$
"""

# Which versions a changeset holds can change only while it is open, and only
# drafts can join. Discarding a draft still takes it out (the cascade), since a
# draft is only ever in an open changeset.
ADMIN_MEMBERSHIP_RULES = """
CREATE FUNCTION admin_membership_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    row_changeset uuid := COALESCE(NEW.changeset_id, OLD.changeset_id);
BEGIN
    IF current_user <> 'recipe_admin' THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    IF (SELECT status FROM changesets WHERE id = row_changeset) <> 'open' THEN
        RAISE EXCEPTION 'changeset % is not open', row_changeset;
    END IF;
    IF TG_OP = 'INSERT' AND (
        SELECT status FROM recipe_versions
        WHERE recipe_id = NEW.recipe_id AND version = NEW.version
    ) IS DISTINCT FROM 'draft' THEN
        RAISE EXCEPTION 'only a draft can join a changeset';
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$
"""

# The admin's login exists only in production (and in tests that create it).
# It gets exactly what phase 2 part 2 needs, named table by table and, on the
# versions, column by column; nothing on the read model.
GRANT_ADMIN = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_admin') THEN
        GRANT INSERT, DELETE ON recipe_versions TO recipe_admin;
        GRANT UPDATE (document, schema_version, sha256, status)
            ON recipe_versions TO recipe_admin;
        GRANT SELECT, INSERT ON changesets TO recipe_admin;
        GRANT UPDATE (title, status, updated_at, submitted_at, report, checked_at,
                      checked_hash, looser_digest)
            ON changesets TO recipe_admin;
        GRANT SELECT, INSERT, DELETE ON changeset_versions TO recipe_admin;
        GRANT SELECT, INSERT ON changeset_ticks TO recipe_admin;
        GRANT INSERT ON audit_log TO recipe_admin;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_api') THEN
        REVOKE ALL ON changesets, changeset_versions, changeset_ticks FROM recipe_api;
    END IF;
END
$$
"""

REVOKE_ADMIN = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_admin') THEN
        REVOKE INSERT, UPDATE, DELETE ON recipe_versions FROM recipe_admin;
        REVOKE INSERT ON audit_log FROM recipe_admin;
    END IF;
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "changesets",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checked_hash", sa.String(length=64), nullable=True),
        sa.Column("looser_digest", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'submitted', 'withdrawn', 'published')",
            name=op.f("ck_changesets_status_known"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(title)) BETWEEN 1 AND 120",
            name=op.f("ck_changesets_title_length"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('submitted', 'published') OR submitted_at IS NOT NULL",
            name=op.f("ck_changesets_submitted_at_when_submitted"),
        ),
        sa.CheckConstraint(
            "(report IS NULL) = (checked_at IS NULL) "
            "AND (report IS NULL) = (checked_hash IS NULL)",
            name=op.f("ck_changesets_report_complete"),
        ),
        sa.CheckConstraint(
            "checked_hash ~ '^[0-9a-f]{64}$' AND looser_digest ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_changesets_hashes_hex"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_changesets")),
    )
    op.create_index(
        "ix_changesets_status_updated_at",
        "changesets",
        ["status", sa.text("updated_at DESC")],
    )
    op.create_table(
        "changeset_versions",
        sa.Column("changeset_id", sa.Uuid(), nullable=False),
        sa.Column("recipe_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["changeset_id"],
            ["changesets.id"],
            name=op.f("fk_changeset_versions_changeset_id_changesets"),
        ),
        # Discarding a draft takes it out of its changeset.
        sa.ForeignKeyConstraint(
            ["recipe_id", "version"],
            ["recipe_versions.recipe_id", "recipe_versions.version"],
            name=op.f("fk_changeset_versions_recipe_id_recipe_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "changeset_id", "recipe_id", name=op.f("pk_changeset_versions")
        ),
        # A version belongs to one changeset.
        sa.UniqueConstraint(
            "recipe_id", "version", name=op.f("uq_changeset_versions_recipe_id_version")
        ),
    )
    op.create_table(
        "changeset_ticks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("changeset_id", sa.Uuid(), nullable=False),
        # Which looser line: "<recipe id>:<rule>", as the report names it.
        sa.Column("line", sa.Text(), nullable=False),
        # The changeset's looser digest when ticked; a later edit changes the
        # digest, so the tick no longer counts (ADR-0028 rule 3).
        sa.Column("looser_digest", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "looser_digest ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_changeset_ticks_looser_digest_hex"),
        ),
        sa.ForeignKeyConstraint(
            ["changeset_id"],
            ["changesets.id"],
            name=op.f("fk_changeset_ticks_changeset_id_changesets"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_changeset_ticks")),
        sa.UniqueConstraint(
            "changeset_id",
            "line",
            "looser_digest",
            name=op.f("uq_changeset_ticks_changeset_id_line_looser_digest"),
        ),
    )
    # At most one unpublished edit per recipe at a time, so two changesets
    # never race to replace the same published version.
    op.create_index(
        "ix_recipe_versions_recipe_id_pending",
        "recipe_versions",
        ["recipe_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('draft', 'in_review')"),
    )
    op.drop_constraint(op.f("ck_audit_log_entity_known"), "audit_log", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_log_entity_known"),
        "audit_log",
        "entity IN ('recipe', 'ingredient', 'changeset')",
    )
    op.execute(VERSIONS_FROZEN)
    op.execute(ADMIN_WRITES_DRAFTS)
    for table in ("recipe_versions", "ingredient_versions"):
        op.execute(
            f"CREATE TRIGGER {table}_admin_writes_drafts "
            f"BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION admin_writes_drafts()"
        )
    op.execute(ADMIN_CHANGESET_RULES)
    op.execute(
        "CREATE TRIGGER changesets_admin_rules BEFORE INSERT OR UPDATE ON changesets "
        "FOR EACH ROW EXECUTE FUNCTION admin_changeset_rules()"
    )
    op.execute(ADMIN_MEMBERSHIP_RULES)
    op.execute(
        "CREATE TRIGGER changeset_versions_admin_rules "
        "BEFORE INSERT OR UPDATE OR DELETE ON changeset_versions "
        "FOR EACH ROW EXECUTE FUNCTION admin_membership_rules()"
    )
    op.execute(
        "CREATE TRIGGER changeset_ticks_append_only "
        "BEFORE UPDATE OR DELETE OR TRUNCATE ON changeset_ticks "
        "FOR EACH STATEMENT EXECUTE FUNCTION append_only()"
    )
    op.execute(GRANT_ADMIN)


def downgrade() -> None:
    # Once the admin has written audit rows about changesets, the old entity
    # check can't be restored (the log is append-only), so this fails loudly
    # instead of losing them.
    op.execute(REVOKE_ADMIN)
    for table in ("recipe_versions", "ingredient_versions"):
        op.execute(f"DROP TRIGGER {table}_admin_writes_drafts ON {table}")
    op.execute("DROP FUNCTION admin_writes_drafts()")
    op.execute(VERSIONS_FROZEN_PHASE_1)
    op.drop_constraint(op.f("ck_audit_log_entity_known"), "audit_log", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_log_entity_known"),
        "audit_log",
        "entity IN ('recipe', 'ingredient')",
    )
    op.drop_index(
        "ix_recipe_versions_recipe_id_pending",
        table_name="recipe_versions",
        postgresql_where=sa.text("status IN ('draft', 'in_review')"),
    )
    op.drop_table("changeset_ticks")
    op.drop_table("changeset_versions")
    op.drop_index("ix_changesets_status_updated_at", table_name="changesets")
    op.drop_table("changesets")
    op.execute("DROP FUNCTION admin_membership_rules()")
    op.execute("DROP FUNCTION admin_changeset_rules()")
