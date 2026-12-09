"""the authoring side: versions, audit log, publish log (ADR-0028 phase 1)

Revision ID: c3d9f7a4e263
Revises: b2c8e6f3a152
Create Date: 2026-12-09 13:16:21.743892
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3d9f7a4e263"
down_revision: str | Sequence[str] | None = "b2c8e6f3a152"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# A version is immutable once it leaves draft. Its status may only move
# forward (in_review to published or rejected, published to superseded), and
# who published it and when are fixed once set, so a published version can
# never be demoted to draft and then edited or deleted. The audit log is
# append-only.
# The table owner could drop these triggers, so the tamper-evident copy is the
# nightly dump under Object Lock (ADR-0028 rule 2).
VERSIONS_FROZEN = """
CREATE FUNCTION versions_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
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
APPEND_ONLY = """
CREATE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END
$$
"""

REVOKE_FROM_API = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_api') THEN
        REVOKE ALL ON recipe_heads, recipe_versions, ingredient_heads,
            ingredient_versions, audit_log FROM recipe_api;
    END IF;
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("before_sha256", sa.String(length=64), nullable=True),
        sa.Column("after_sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "entity IN ('recipe', 'ingredient')", name=op.f("ck_audit_log_entity_known")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
    )
    op.create_index(
        "ix_audit_log_entity_entity_id",
        "audit_log",
        ["entity", "entity_id"],
        unique=False,
    )
    op.create_table(
        "ingredient_heads",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("published_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('live', 'retired')",
            name=op.f("ck_ingredient_heads_status_known"),
        ),
        sa.CheckConstraint(
            "position >= 0", name=op.f("ck_ingredient_heads_position_not_negative")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingredient_heads")),
        sa.UniqueConstraint(
            "position",
            deferrable=True,
            initially="DEFERRED",
            name=op.f("uq_ingredient_heads_position"),
        ),
    )
    op.create_table(
        "publish_log",
        sa.Column("counter", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("recipe_ids", sa.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("ingredient_ids", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("counter", name=op.f("pk_publish_log")),
    )
    op.create_table(
        "recipe_heads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("file", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("published_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "file ~ '^[a-z0-9-]+\\.toml$'", name=op.f("ck_recipe_heads_file_name")
        ),
        sa.CheckConstraint(
            "status IN ('live', 'retired')", name=op.f("ck_recipe_heads_status_known")
        ),
        sa.CheckConstraint(
            "position >= 0", name=op.f("ck_recipe_heads_position_not_negative")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipe_heads")),
        sa.UniqueConstraint(
            "file",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name=op.f("uq_recipe_heads_file_position"),
        ),
    )
    op.create_table(
        "ingredient_versions",
        sa.Column("ingredient_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("based_on", sa.Integer(), nullable=True),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("publisher", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status IN ('published', 'superseded')) = (published_at IS NOT NULL)",
            name=op.f("ck_ingredient_versions_published_at_when_published"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_ingredient_versions_sha256_hex")
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'in_review', 'published', 'superseded', 'rejected')",
            name=op.f("ck_ingredient_versions_status_known"),
        ),
        sa.CheckConstraint(
            "version > 0", name=op.f("ck_ingredient_versions_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["ingredient_id"],
            ["ingredient_heads.id"],
            name=op.f("fk_ingredient_versions_ingredient_id_ingredient_heads"),
        ),
        sa.PrimaryKeyConstraint(
            "ingredient_id", "version", name=op.f("pk_ingredient_versions")
        ),
    )
    op.create_index(
        "ix_ingredient_versions_ingredient_id_published",
        "ingredient_versions",
        ["ingredient_id"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
    )
    op.create_table(
        "recipe_versions",
        sa.Column("recipe_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("based_on", sa.Integer(), nullable=True),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("publisher", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status IN ('published', 'superseded')) = (published_at IS NOT NULL)",
            name=op.f("ck_recipe_versions_published_at_when_published"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_recipe_versions_sha256_hex")
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'in_review', 'published', 'superseded', 'rejected')",
            name=op.f("ck_recipe_versions_status_known"),
        ),
        sa.CheckConstraint(
            "version > 0", name=op.f("ck_recipe_versions_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["recipe_id"],
            ["recipe_heads.id"],
            name=op.f("fk_recipe_versions_recipe_id_recipe_heads"),
        ),
        sa.PrimaryKeyConstraint(
            "recipe_id", "version", name=op.f("pk_recipe_versions")
        ),
    )
    op.create_index(
        "ix_recipe_versions_recipe_id_published",
        "recipe_versions",
        ["recipe_id"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
    )
    op.execute(VERSIONS_FROZEN)
    op.execute(APPEND_ONLY)
    for table in ("recipe_versions", "ingredient_versions"):
        op.execute(
            f"CREATE TRIGGER {table}_frozen BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION versions_frozen()"
        )
    op.execute(
        "CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE OR TRUNCATE "
        "ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION append_only()"
    )
    # The API's role reads the read model only (ADR-0028 rule 4). Default
    # privileges (ADR-0024 rule 7) would give it SELECT on these new tables;
    # publish_log it keeps, to notice publishes (rule 6). The role exists
    # only in production.
    op.execute(REVOKE_FROM_API)


def downgrade() -> None:
    # Dropping a table drops its triggers.
    op.drop_index(
        "ix_recipe_versions_recipe_id_published",
        table_name="recipe_versions",
        postgresql_where=sa.text("status = 'published'"),
    )
    op.drop_table("recipe_versions")
    op.drop_index(
        "ix_ingredient_versions_ingredient_id_published",
        table_name="ingredient_versions",
        postgresql_where=sa.text("status = 'published'"),
    )
    op.drop_table("ingredient_versions")
    op.drop_table("recipe_heads")
    op.drop_table("publish_log")
    op.drop_table("ingredient_heads")
    op.drop_index("ix_audit_log_entity_entity_id", table_name="audit_log")
    op.drop_table("audit_log")
    op.execute("DROP FUNCTION append_only()")
    op.execute("DROP FUNCTION versions_frozen()")
