"""publish requests and publish_changeset() (ADR-0028 phase 3a)

Revision ID: eacd26aef1fc
Revises: ed79387e0954
Create Date: 2026-12-09 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "eacd26aef1fc"
down_revision: str | Sequence[str] | None = "ed79387e0954"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The one way to write the read model once recipes live in the database
# (ADR-0028 rule 4). It runs as the table owner (SECURITY DEFINER) and only the
# publisher's login may call it. It cannot run the Python food-safety checks,
# so it doesn't claim to: it refuses unless the caller passes the fingerprint
# of exactly the versions it checked and the looser digest the reviewers
# ticked, and it then changes everything in one transaction, with audit rows.
#
# p_fingerprint: sha256 hex of "<recipe>:<version>:<sha256>:<base sha256>"
#   for each member version, sorted by recipe id, joined by ",".
# p_rows: {"recipes": [...], "recipe_ingredients": [...], ...}, the read-model
#   rows of the changeset's recipes, computed by the publisher's own loader.
PUBLISH_CHANGESET = """
CREATE FUNCTION publish_changeset(
    p_request uuid,
    p_fingerprint text,
    p_looser_digest text,
    p_rows jsonb
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    request publish_requests%ROWTYPE;
    cs changesets%ROWTYPE;
    ids uuid[];
    fingerprint text;
    authors text[];
    missing_ticks int;
    counter bigint;
    child text;
    cols text;
BEGIN
    IF (SELECT recipes_source FROM catalog_state) IS DISTINCT FROM 'database' THEN
        RAISE EXCEPTION 'recipes still come from Git: publishing is off until the flip';
    END IF;
    -- The same lock as `db sync`, so the two never interleave, and one
    -- publish at a time.
    PERFORM pg_advisory_xact_lock(99359205);

    SELECT * INTO request FROM publish_requests WHERE id = p_request FOR UPDATE;
    IF NOT FOUND OR request.status <> 'running' THEN
        RAISE EXCEPTION 'publish request % is not running', p_request;
    END IF;
    SELECT * INTO cs FROM changesets WHERE id = request.changeset_id FOR UPDATE;
    IF cs.status <> 'submitted' THEN
        RAISE EXCEPTION 'changeset % is %, not submitted', cs.id, cs.status;
    END IF;

    SELECT array_agg(m.recipe_id ORDER BY m.recipe_id),
           string_agg(format('%s:%s:%s:%s', v.recipe_id, v.version, v.sha256, b.sha256),
                      ',' ORDER BY v.recipe_id)
      INTO ids, fingerprint
      FROM changeset_versions m
      JOIN recipe_versions v ON v.recipe_id = m.recipe_id AND v.version = m.version
      JOIN recipe_heads h ON h.id = v.recipe_id
      JOIN recipe_versions b ON b.recipe_id = h.id AND b.version = h.published_version
     WHERE m.changeset_id = cs.id
       AND v.status = 'in_review'
       AND v.based_on = h.published_version;
    IF ids IS NULL OR cardinality(ids) <> (
        SELECT count(*) FROM changeset_versions WHERE changeset_id = cs.id
    ) THEN
        RAISE EXCEPTION 'a version in changeset % is no longer based on what is live',
            cs.id;
    END IF;
    IF encode(sha256(convert_to(fingerprint, 'UTF8')), 'hex') <> p_fingerprint THEN
        RAISE EXCEPTION 'the checked versions are not the versions in changeset %',
            cs.id;
    END IF;

    -- Everyone who wrote part of the change (decision D4): the opener, each
    -- version's author, and whoever started or saved a member version. The
    -- admin counts the same people (editing._authors).
    SELECT array_agg(DISTINCT who) INTO authors FROM (
        SELECT cs.author AS who
        UNION SELECT v.author FROM changeset_versions m
          JOIN recipe_versions v ON v.recipe_id = m.recipe_id AND v.version = m.version
         WHERE m.changeset_id = cs.id
        UNION SELECT a.actor FROM audit_log a
          JOIN changeset_versions m
            ON a.entity_id = m.recipe_id::text AND a.version = m.version
         WHERE m.changeset_id = cs.id AND a.entity = 'recipe'
           AND a.action IN ('start draft', 'save draft')
    ) AS everyone;

    -- Every looser line confirmed against the digest the publisher computed,
    -- which must be the one the reviewers saw, by someone who didn't write
    -- the change, or by an author with a typed reason (the admin lets only
    -- the owner give one). A tick that breaks this rule doesn't count, even
    -- if it reached the table.
    IF p_looser_digest IS DISTINCT FROM cs.looser_digest THEN
        RAISE EXCEPTION 'the looser lines changed since review';
    END IF;
    SELECT count(*) INTO missing_ticks
      FROM jsonb_array_elements_text(cs.report -> 'looser_lines') AS l(line_text)
     WHERE NOT EXISTS (
        SELECT FROM changeset_ticks t
         WHERE t.changeset_id = cs.id AND t.line = l.line_text
           AND t.looser_digest = p_looser_digest
           AND (t.actor <> ALL (authors) OR btrim(t.reason) <> '')
     );
    IF missing_ticks > 0 THEN
        RAISE EXCEPTION '% looser line(s) are not confirmed by a reviewer',
            missing_ticks;
    END IF;

    -- No one publishes their own work, except with a reason.
    IF request.requested_by = ANY (authors) AND btrim(request.reason) = '' THEN
        RAISE EXCEPTION 'you wrote part of this change: publishing it needs a reason';
    END IF;

    -- Only live recipes: a retired one stays retired.
    IF EXISTS (SELECT FROM recipe_heads WHERE id = ANY (ids) AND status <> 'live') THEN
        RAISE EXCEPTION 'changeset % holds a retired recipe', cs.id;
    END IF;

    -- The rows must be exactly the changeset's recipes.
    IF (SELECT array_agg((r ->> 'id')::uuid ORDER BY (r ->> 'id')::uuid)
          FROM jsonb_array_elements(p_rows -> 'recipes') AS r) IS DISTINCT FROM ids THEN
        RAISE EXCEPTION 'the rows are not the recipes of changeset %', cs.id;
    END IF;

    FOREACH child IN ARRAY ARRAY[
        'recipe_ingredients', 'recipe_pairings', 'recipe_search_names', 'recipe_steps'
    ] LOOP
        IF EXISTS (
            SELECT FROM jsonb_array_elements(COALESCE(p_rows -> child, '[]'))
                AS r
             WHERE NOT COALESCE((r ->> 'recipe_id')::uuid = ANY (ids), false)
        ) THEN
            RAISE EXCEPTION 'the % rows are not for the recipes of changeset %',
                child, cs.id;
        END IF;
    END LOOP;

    -- The read model: update each recipe row, then replace its children.
    -- Only the columns the rows carry are written, as `db sync` does, so a
    -- column the publisher doesn't compute keeps its value.
    SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position)
      INTO cols FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = 'recipes'
       AND is_generated = 'NEVER' AND column_name <> 'id'
       AND column_name IN (
           SELECT jsonb_object_keys(p_rows -> 'recipes' -> 0)
       );
    EXECUTE format(
        'UPDATE recipes AS t SET (%1$s) = (SELECT %1$s FROM jsonb_populate_record('
        'NULL::recipes, r)) FROM jsonb_array_elements($1) AS r '
        'WHERE t.id = (r ->> ''id'')::uuid', cols)
      USING p_rows -> 'recipes';
    FOREACH child IN ARRAY ARRAY[
        'recipe_ingredients', 'recipe_pairings', 'recipe_search_names', 'recipe_steps'
    ] LOOP
        EXECUTE format('DELETE FROM %I WHERE recipe_id = ANY ($1)', child) USING ids;
        SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position)
          INTO cols FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = child
           AND is_generated = 'NEVER' AND is_identity = 'NO'
           AND column_name IN (
               SELECT jsonb_object_keys(p_rows -> child -> 0)
           );
        CONTINUE WHEN cols IS NULL;
        EXECUTE format(
            'INSERT INTO %1$I (%2$s) SELECT %2$s FROM jsonb_populate_recordset('
            'NULL::%1$I, $1)', child, cols)
          USING COALESCE(p_rows -> child, '[]'::jsonb);
    END LOOP;

    -- The versions and heads.
    UPDATE recipe_versions SET status = 'superseded'
     WHERE recipe_id = ANY (ids) AND status = 'published';
    UPDATE recipe_versions v
       SET status = 'published', publisher = request.requested_by, published_at = now()
      FROM changeset_versions m
     WHERE m.changeset_id = cs.id
       AND v.recipe_id = m.recipe_id AND v.version = m.version;
    UPDATE recipe_heads h SET published_version = m.version, updated_at = now()
      FROM changeset_versions m
     WHERE m.changeset_id = cs.id AND h.id = m.recipe_id;
    UPDATE changesets SET status = 'published', updated_at = now() WHERE id = cs.id;

    -- A recipe publish leaves the catalog as it is, so the log carries the
    -- current catalog hash; ingredient publishes (phase 3b) change it.
    INSERT INTO publish_log (at, actor, recipe_ids, ingredient_ids, content_hash)
    VALUES (now(), request.requested_by, ids, '{}',
            (SELECT content_hash FROM catalog_state))
    RETURNING publish_log.counter INTO counter;

    INSERT INTO audit_log
        (at, actor, action, entity, entity_id, version, after_sha256, detail)
    SELECT now(), request.requested_by, 'publish', 'recipe', v.recipe_id::text,
           v.version,
           v.sha256, jsonb_build_object('changeset', cs.id, 'publish', counter)
      FROM changeset_versions m
      JOIN recipe_versions v ON v.recipe_id = m.recipe_id AND v.version = m.version
     WHERE m.changeset_id = cs.id;
    INSERT INTO audit_log (at, actor, action, entity, entity_id, detail)
    VALUES (now(), request.requested_by, 'publish', 'changeset', cs.id::text,
            jsonb_build_object('publish', counter, 'request', request.id,
                               'reason', request.reason));

    UPDATE publish_requests
       SET status = 'published', finished_at = now(), publish_counter = counter,
           outcome = format('Published %s recipe(s), publish #%s',
                            cardinality(ids), counter)
     WHERE id = request.id;
    RETURN counter;
END
$$
"""

# A request only moves forward: pending to running or refused, running to
# published or refused. The admin may only insert a pending request; only
# publish_changeset() (running as the owner) marks one published.
REQUEST_RULES = """
CREATE FUNCTION publish_request_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' OR NEW.started_at IS NOT NULL
           OR NEW.finished_at IS NOT NULL OR NEW.outcome IS NOT NULL
           OR NEW.publish_counter IS NOT NULL THEN
            RAISE EXCEPTION 'a publish request starts as pending';
        END IF;
        RETURN NEW;
    END IF;
    IF current_user = 'recipe_admin' THEN
        RAISE EXCEPTION 'recipe_admin may only ask for a publish';
    END IF;
    IF NEW.id <> OLD.id OR NEW.changeset_id <> OLD.changeset_id
       OR NEW.requested_by <> OLD.requested_by OR NEW.requested_at <> OLD.requested_at
       OR NEW.reason <> OLD.reason THEN
        RAISE EXCEPTION 'who asked to publish what can''t be changed';
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
        (OLD.status = 'pending' AND NEW.status IN ('running', 'refused'))
        OR (OLD.status = 'running' AND NEW.status IN ('published', 'refused'))
    ) THEN
        RAISE EXCEPTION 'a publish request can''t move from % to %',
            OLD.status, NEW.status;
    END IF;
    IF OLD.status IN ('published', 'refused') THEN
        RAISE EXCEPTION 'a finished publish request can''t change';
    END IF;
    IF NEW.status = 'published' AND current_user = 'recipe_publisher' THEN
        RAISE EXCEPTION 'only publish_changeset() marks a request published';
    END IF;
    RETURN NEW;
END
$$
"""

REVOKE_PUBLIC = (
    "REVOKE ALL ON FUNCTION publish_changeset(uuid, text, text, jsonb) FROM PUBLIC"
)

GRANTS = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_admin') THEN
        GRANT SELECT, INSERT ON publish_requests TO recipe_admin;
        -- So the admin can say publishing is off before the flip.
        GRANT SELECT (recipes_source) ON catalog_state TO recipe_admin;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_publisher') THEN
        GRANT SELECT ON recipe_heads, recipe_versions, ingredient_heads,
            ingredient_versions, changesets, changeset_versions, changeset_ticks,
            catalog_state, categories, publish_log, publish_requests
            TO recipe_publisher;
        GRANT UPDATE (status, started_at, finished_at, outcome)
            ON publish_requests TO recipe_publisher;
        GRANT EXECUTE ON FUNCTION publish_changeset(uuid, text, text, jsonb)
            TO recipe_publisher;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_api') THEN
        REVOKE ALL ON publish_requests FROM recipe_api;
    END IF;
END
$$
"""


def upgrade() -> None:
    op.add_column(
        "catalog_state",
        sa.Column(
            "recipes_source",
            sa.Text(),
            server_default=sa.text("'git'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_catalog_state_recipes_source_known"),
        "catalog_state",
        "recipes_source IN ('git', 'database')",
    )
    op.create_table(
        "publish_requests",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("changeset_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "status", sa.Text(), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("publish_counter", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'published', 'refused')",
            name=op.f("ck_publish_requests_status_known"),
        ),
        sa.CheckConstraint(
            "char_length(reason) <= 600", name=op.f("ck_publish_requests_reason_length")
        ),
        sa.CheckConstraint(
            "(status = 'published') = (publish_counter IS NOT NULL)",
            name=op.f("ck_publish_requests_counter_when_published"),
        ),
        sa.CheckConstraint(
            "(status IN ('published', 'refused')) = (finished_at IS NOT NULL)",
            name=op.f("ck_publish_requests_finished_when_done"),
        ),
        sa.ForeignKeyConstraint(
            ["changeset_id"],
            ["changesets.id"],
            name=op.f("fk_publish_requests_changeset_id_changesets"),
        ),
        sa.ForeignKeyConstraint(
            ["publish_counter"],
            ["publish_log.counter"],
            name=op.f("fk_publish_requests_publish_counter_publish_log"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publish_requests")),
    )
    op.create_index(
        "ix_publish_requests_changeset_id_in_flight",
        "publish_requests",
        ["changeset_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )
    op.create_index(
        "ix_publish_requests_status_requested_at",
        "publish_requests",
        ["status", "requested_at"],
    )
    op.execute(REQUEST_RULES)
    op.execute(
        "CREATE TRIGGER publish_requests_rules "
        "BEFORE INSERT OR UPDATE ON publish_requests "
        "FOR EACH ROW EXECUTE FUNCTION publish_request_rules()"
    )
    op.execute(PUBLISH_CHANGESET)
    op.execute(REVOKE_PUBLIC)
    op.execute(GRANTS)


def downgrade() -> None:
    op.execute("DROP FUNCTION publish_changeset(uuid, text, text, jsonb)")
    op.execute("DROP TRIGGER publish_requests_rules ON publish_requests")
    op.execute("DROP FUNCTION publish_request_rules()")
    op.drop_index(
        "ix_publish_requests_status_requested_at", table_name="publish_requests"
    )
    op.drop_index(
        "ix_publish_requests_changeset_id_in_flight", table_name="publish_requests"
    )
    op.drop_table("publish_requests")
    op.drop_constraint(
        op.f("ck_catalog_state_recipes_source_known"), "catalog_state", type_="check"
    )
    op.drop_column("catalog_state", "recipes_source")
