"""ingredient drafts in changesets, and their publish (ADR-0028 phase 3b)

Revision ID: a7c3e9f1b254
Revises: bbadd5107e53
Create Date: 2027-01-02 15:00:00.000000

- `catalog_state.ingredients_source`: 'git' until the catalog flip, like
  `recipes_source`. publish_changeset() refuses a changeset with ingredient
  versions while it is 'git', so nothing changes for users until the flip.
- `changeset_ingredient_versions`: the ingredient versions of a changeset,
  with the same rules as `changeset_versions`, and at most one unpublished
  edit per ingredient.
- The admin's login may write ingredient drafts on the same terms as recipe
  drafts (the next version, based on the published one, never published).
- publish_changeset() publishes ingredient versions too (rule 2a, rule 3):
  the publisher passes the new catalog rows, the new catalog `content_hash`
  and the rows of EVERY recipe that uses a changed ingredient, computed with
  the changeset's catalog. The function works out that set of recipes itself
  from `recipe_ingredients` and refuses rows for any other set, so no recipe
  keeps an answer computed from the old catalog. A changeset with recipe
  versions only is published exactly as before (same fingerprint, same rows).
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9f1b254"
down_revision: str | Sequence[str] | None = "bbadd5107e53"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, file: str) -> object:
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError(f"{file} is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The function as the previous revisions left it, for the downgrade.
PREVIOUS_PUBLISH: str = _load(
    "carry_8939292df1b4", "20261210_8939292df1b4_carry_drafts.py"
).CARRIED  # type: ignore[attr-defined]
_changesets = _load("changesets_ed79387e0954", "20261209_ed79387e0954_changesets.py")
PREVIOUS_WRITES_DRAFTS: str = _changesets.ADMIN_WRITES_DRAFTS.replace(  # type: ignore[attr-defined]
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
)
PREVIOUS_MEMBERSHIP: str = _changesets.ADMIN_MEMBERSHIP_RULES.replace(  # type: ignore[attr-defined]
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
)

# As before, plus: an ingredient draft is the next version of its ingredient,
# edited from the published one.
ADMIN_WRITES_DRAFTS = """
CREATE OR REPLACE FUNCTION admin_writes_drafts() RETURNS trigger LANGUAGE plpgsql AS $$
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
    IF TG_OP = 'INSERT' AND TG_TABLE_NAME = 'ingredient_versions' THEN
        IF NEW.version IS DISTINCT FROM (
            SELECT max(version) + 1 FROM ingredient_versions
             WHERE ingredient_id = NEW.ingredient_id
        ) THEN
            RAISE EXCEPTION 'a draft must be the next version of its ingredient';
        END IF;
        IF NEW.based_on IS DISTINCT FROM (
            SELECT published_version FROM ingredient_heads WHERE id = NEW.ingredient_id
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

# As before, for both membership tables.
ADMIN_MEMBERSHIP_RULES = """
CREATE OR REPLACE FUNCTION admin_membership_rules() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    row_changeset uuid := COALESCE(NEW.changeset_id, OLD.changeset_id);
    draft_status text;
BEGIN
    IF current_user <> 'recipe_admin' THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    IF (SELECT status FROM changesets WHERE id = row_changeset) <> 'open' THEN
        RAISE EXCEPTION 'changeset % is not open', row_changeset;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF TG_TABLE_NAME = 'changeset_ingredient_versions' THEN
            SELECT status INTO draft_status FROM ingredient_versions
             WHERE ingredient_id = NEW.ingredient_id AND version = NEW.version;
        ELSE
            SELECT status INTO draft_status FROM recipe_versions
             WHERE recipe_id = NEW.recipe_id AND version = NEW.version;
        END IF;
        IF draft_status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'only a draft can join a changeset';
        END IF;
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$
"""

# p_fingerprint: sha256 hex of the recipe part, as before: for each member
#   recipe version "<recipe>:<version>:<sha256>:<base sha256>", sorted by
#   recipe id, joined by ",". When the changeset holds ingredient versions,
#   "|" and the same for each ingredient version, sorted by id (bytewise),
#   follow it.
# p_rows: as before, plus for an ingredient changeset "ingredients" and
#   "ingredient_search_terms" (the changed ingredients' read-model rows) and
#   "content_hash" (the new catalog's). "recipes" and its children then hold
#   every recipe that uses a changed ingredient as well as the changeset's
#   own recipes.
PUBLISH_CHANGESET = """
CREATE OR REPLACE FUNCTION publish_changeset(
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
    ingredient_ids text[];
    rewrite uuid[];
    recipe_count int;
    ingredient_count int;
    fingerprint text;
    ingredient_part text;
    new_hash text;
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

    SELECT count(*) INTO recipe_count FROM changeset_versions
     WHERE changeset_id = cs.id;
    SELECT count(*) INTO ingredient_count FROM changeset_ingredient_versions
     WHERE changeset_id = cs.id;
    IF recipe_count + ingredient_count = 0 THEN
        RAISE EXCEPTION 'changeset % is empty', cs.id;
    END IF;
    IF ingredient_count > 0 AND (SELECT ingredients_source FROM catalog_state)
           IS DISTINCT FROM 'database' THEN
        RAISE EXCEPTION 'the catalog still comes from Git: '
            'ingredient publishing is off until the catalog flip';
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
    SELECT array_agg(m.ingredient_id ORDER BY m.ingredient_id COLLATE "C"),
           string_agg(format('%s:%s:%s:%s', v.ingredient_id, v.version, v.sha256,
                             b.sha256),
                      ',' ORDER BY v.ingredient_id COLLATE "C")
      INTO ingredient_ids, ingredient_part
      FROM changeset_ingredient_versions m
      JOIN ingredient_versions v
        ON v.ingredient_id = m.ingredient_id AND v.version = m.version
      JOIN ingredient_heads h ON h.id = v.ingredient_id
      JOIN ingredient_versions b
        ON b.ingredient_id = h.id AND b.version = h.published_version
     WHERE m.changeset_id = cs.id
       AND v.status = 'in_review'
       AND v.based_on = h.published_version;
    ids := COALESCE(ids, '{}');
    ingredient_ids := COALESCE(ingredient_ids, '{}');
    IF cardinality(ids) <> recipe_count
       OR cardinality(ingredient_ids) <> ingredient_count THEN
        RAISE EXCEPTION 'a version in changeset % is no longer based on what is live',
            cs.id;
    END IF;
    fingerprint := COALESCE(fingerprint, '');
    IF ingredient_count > 0 THEN
        fingerprint := fingerprint || '|' || ingredient_part;
    END IF;
    IF encode(sha256(convert_to(fingerprint, 'UTF8')), 'hex') <> p_fingerprint THEN
        RAISE EXCEPTION 'the checked versions are not the versions in changeset %',
            cs.id;
    END IF;

    -- Everyone who wrote part of the change (decision D4): the opener, each
    -- version's author, whoever started or saved a member version, and the
    -- authors a carried draft brought with it. The admin counts the same
    -- people (editing._authors).
    SELECT array_agg(DISTINCT who) INTO authors FROM (
        SELECT cs.author AS who
        UNION SELECT v.author FROM changeset_versions m
          JOIN recipe_versions v ON v.recipe_id = m.recipe_id AND v.version = m.version
         WHERE m.changeset_id = cs.id
        UNION SELECT v.author FROM changeset_ingredient_versions m
          JOIN ingredient_versions v
            ON v.ingredient_id = m.ingredient_id AND v.version = m.version
         WHERE m.changeset_id = cs.id
        UNION SELECT a.actor FROM audit_log a
          JOIN changeset_versions m
            ON a.entity_id = m.recipe_id::text AND a.version = m.version
         WHERE m.changeset_id = cs.id AND a.entity = 'recipe'
           AND a.action IN ('start draft', 'save draft')
        UNION SELECT a.actor FROM audit_log a
          JOIN changeset_ingredient_versions m
            ON a.entity_id = m.ingredient_id AND a.version = m.version
         WHERE m.changeset_id = cs.id AND a.entity = 'ingredient'
           AND a.action IN ('start draft', 'save draft')
        UNION SELECT jsonb_array_elements_text(a.detail -> 'authors')
          FROM audit_log a
          JOIN changeset_versions m
            ON a.entity_id = m.recipe_id::text AND a.version = m.version
         WHERE m.changeset_id = cs.id AND a.entity = 'recipe'
           AND a.action = 'carry draft'
           AND jsonb_typeof(a.detail -> 'authors') = 'array'
        UNION SELECT jsonb_array_elements_text(a.detail -> 'authors')
          FROM audit_log a
          JOIN changeset_ingredient_versions m
            ON a.entity_id = m.ingredient_id AND a.version = m.version
         WHERE m.changeset_id = cs.id AND a.entity = 'ingredient'
           AND a.action = 'carry draft'
           AND jsonb_typeof(a.detail -> 'authors') = 'array'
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

    -- The recipes whose rows are rewritten: the changeset's own, and every
    -- recipe that uses a changed ingredient today (rule 2a). A recipe that
    -- starts using one is in the changeset, so it is in the first set.
    SELECT COALESCE(array_agg(DISTINCT r ORDER BY r), '{}') INTO rewrite FROM (
        SELECT unnest(ids) AS r
        UNION SELECT recipe_id FROM recipe_ingredients
         WHERE ingredient_id = ANY (ingredient_ids)
    ) AS every_recipe;

    -- The rows must be exactly those recipes.
    IF (SELECT COALESCE(array_agg((r ->> 'id')::uuid ORDER BY (r ->> 'id')::uuid), '{}')
          FROM jsonb_array_elements(COALESCE(p_rows -> 'recipes', '[]')) AS r)
       IS DISTINCT FROM rewrite THEN
        RAISE EXCEPTION 'the rows are not the recipes of changeset %', cs.id;
    END IF;

    FOREACH child IN ARRAY ARRAY[
        'recipe_ingredients', 'recipe_pairings', 'recipe_search_names', 'recipe_steps'
    ] LOOP
        IF EXISTS (
            SELECT FROM jsonb_array_elements(COALESCE(p_rows -> child, '[]'))
                AS r
             WHERE NOT COALESCE((r ->> 'recipe_id')::uuid = ANY (rewrite), false)
        ) THEN
            RAISE EXCEPTION 'the % rows are not for the recipes of changeset %',
                child, cs.id;
        END IF;
    END LOOP;

    IF ingredient_count > 0 THEN
        IF (SELECT COALESCE(array_agg(r ->> 'id' ORDER BY (r ->> 'id') COLLATE "C"),
                            '{}')
              FROM jsonb_array_elements(COALESCE(p_rows -> 'ingredients', '[]')) AS r)
           IS DISTINCT FROM ingredient_ids THEN
            RAISE EXCEPTION
                'the ingredient rows are not the ingredients of changeset %', cs.id;
        END IF;
        IF EXISTS (
            SELECT FROM jsonb_array_elements(
                COALESCE(p_rows -> 'ingredient_search_terms', '[]')) AS r
             WHERE NOT COALESCE(r ->> 'ingredient_id' = ANY (ingredient_ids), false)
        ) THEN
            RAISE EXCEPTION
                'the search terms are not for the ingredients of changeset %', cs.id;
        END IF;
        -- Editing only: a new ingredient needs its read-model row first.
        IF (SELECT count(*) FROM ingredients WHERE id = ANY (ingredient_ids))
           <> ingredient_count THEN
            RAISE EXCEPTION 'changeset % holds an ingredient the catalog doesn''t have',
                cs.id;
        END IF;
        new_hash := p_rows ->> 'content_hash';
        IF new_hash IS NULL OR new_hash !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'an ingredient publish needs the new catalog hash';
        END IF;
    ELSIF p_rows ? 'ingredients' OR p_rows ? 'ingredient_search_terms'
          OR p_rows ? 'content_hash' THEN
        RAISE EXCEPTION 'changeset % holds no ingredients', cs.id;
    END IF;

    -- The read model: update each recipe row, then replace its children.
    -- Only the columns the rows carry are written, as `db sync` does, so a
    -- column the publisher doesn't compute keeps its value.
    IF cardinality(rewrite) > 0 THEN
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
            'recipe_ingredients', 'recipe_pairings', 'recipe_search_names',
            'recipe_steps'
        ] LOOP
            EXECUTE format('DELETE FROM %I WHERE recipe_id = ANY ($1)', child)
              USING rewrite;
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
    END IF;

    -- The catalog: each changed ingredient's row and search terms.
    IF ingredient_count > 0 THEN
        SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position)
          INTO cols FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = 'ingredients'
           AND is_generated = 'NEVER' AND column_name <> 'id'
           AND column_name IN (
               SELECT jsonb_object_keys(p_rows -> 'ingredients' -> 0)
           );
        EXECUTE format(
            'UPDATE ingredients AS t SET (%1$s) = (SELECT %1$s FROM '
            'jsonb_populate_record(NULL::ingredients, r)) '
            'FROM jsonb_array_elements($1) AS r WHERE t.id = r ->> ''id''', cols)
          USING p_rows -> 'ingredients';
        DELETE FROM ingredient_search_terms WHERE ingredient_id = ANY (ingredient_ids);
        INSERT INTO ingredient_search_terms (ingredient_id, position, term)
        SELECT ingredient_id, position, term
          FROM jsonb_populate_recordset(NULL::ingredient_search_terms,
                                        COALESCE(p_rows -> 'ingredient_search_terms',
                                                 '[]'::jsonb));
        -- Retiring an ingredient is refused while a live recipe uses it.
        IF EXISTS (
            SELECT FROM recipe_ingredients ri
              JOIN ingredients i ON i.id = ri.ingredient_id
              JOIN recipe_heads h ON h.id = ri.recipe_id
             WHERE i.retired AND h.status = 'live'
               AND ri.ingredient_id = ANY (ingredient_ids)
        ) THEN
            RAISE EXCEPTION
                'a live recipe still uses an ingredient changeset % retires', cs.id;
        END IF;
        UPDATE catalog_state SET content_hash = new_hash;
    END IF;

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
    UPDATE ingredient_versions SET status = 'superseded'
     WHERE ingredient_id = ANY (ingredient_ids) AND status = 'published';
    UPDATE ingredient_versions v
       SET status = 'published', publisher = request.requested_by, published_at = now()
      FROM changeset_ingredient_versions m
     WHERE m.changeset_id = cs.id
       AND v.ingredient_id = m.ingredient_id AND v.version = m.version;
    UPDATE ingredient_heads h
       SET published_version = m.version, updated_at = now(),
           status = CASE
               WHEN COALESCE((v.document -> 'ingredient' ->> 'retired')::boolean, false)
               THEN 'retired' ELSE 'live' END
      FROM changeset_ingredient_versions m
      JOIN ingredient_versions v
        ON v.ingredient_id = m.ingredient_id AND v.version = m.version
     WHERE m.changeset_id = cs.id AND h.id = m.ingredient_id;
    UPDATE changesets SET status = 'published', updated_at = now() WHERE id = cs.id;

    -- The log names every recipe whose rows changed and every ingredient, so
    -- API instances reload both (rule 6).
    INSERT INTO publish_log (at, actor, recipe_ids, ingredient_ids, content_hash)
    VALUES (now(), request.requested_by, rewrite, ingredient_ids,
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
    INSERT INTO audit_log
        (at, actor, action, entity, entity_id, version, after_sha256, detail)
    SELECT now(), request.requested_by, 'publish', 'ingredient', v.ingredient_id,
           v.version,
           v.sha256, jsonb_build_object('changeset', cs.id, 'publish', counter)
      FROM changeset_ingredient_versions m
      JOIN ingredient_versions v
        ON v.ingredient_id = m.ingredient_id AND v.version = m.version
     WHERE m.changeset_id = cs.id;
    INSERT INTO audit_log (at, actor, action, entity, entity_id, detail)
    VALUES (now(), request.requested_by, 'publish', 'changeset', cs.id::text,
            jsonb_build_object('publish', counter, 'request', request.id,
                               'reason', request.reason,
                               'recipes_rewritten', cardinality(rewrite)));

    UPDATE publish_requests
       SET status = 'published', finished_at = now(), publish_counter = counter,
           outcome = CASE WHEN ingredient_count = 0
               THEN format('Published %s recipe(s), publish #%s', recipe_count, counter)
               ELSE format('Published %s ingredient(s) and %s recipe(s), '
                           'rewrote %s recipe(s), publish #%s',
                           ingredient_count, recipe_count, cardinality(rewrite),
                           counter)
           END
     WHERE id = request.id;
    RETURN counter;
END
$$
"""

GRANTS = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_admin') THEN
        GRANT INSERT, DELETE ON ingredient_versions TO recipe_admin;
        GRANT UPDATE (document, schema_version, sha256, status)
            ON ingredient_versions TO recipe_admin;
        GRANT SELECT, INSERT, DELETE ON changeset_ingredient_versions TO recipe_admin;
        GRANT SELECT (ingredients_source) ON catalog_state TO recipe_admin;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_publisher') THEN
        GRANT SELECT ON changeset_ingredient_versions TO recipe_publisher;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_api') THEN
        REVOKE ALL ON changeset_ingredient_versions FROM recipe_api;
    END IF;
END
$$
"""

REVOKES = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_admin') THEN
        REVOKE INSERT, UPDATE, DELETE ON ingredient_versions FROM recipe_admin;
        REVOKE SELECT (ingredients_source) ON catalog_state FROM recipe_admin;
    END IF;
END
$$
"""


def upgrade() -> None:
    op.add_column(
        "catalog_state",
        sa.Column(
            "ingredients_source",
            sa.Text(),
            server_default=sa.text("'git'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_catalog_state_ingredients_source_known"),
        "catalog_state",
        "ingredients_source IN ('git', 'database')",
    )
    op.create_index(
        "ix_ingredient_versions_ingredient_id_pending",
        "ingredient_versions",
        ["ingredient_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('draft', 'in_review')"),
    )
    op.create_table(
        "changeset_ingredient_versions",
        sa.Column("changeset_id", sa.Uuid(), nullable=False),
        sa.Column("ingredient_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["changeset_id"],
            ["changesets.id"],
            name=op.f("fk_changeset_ingredient_versions_changeset_id_changesets"),
        ),
        sa.ForeignKeyConstraint(
            ["ingredient_id", "version"],
            ["ingredient_versions.ingredient_id", "ingredient_versions.version"],
            name=op.f(
                "fk_changeset_ingredient_versions_ingredient_id_ingredient_versions"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "changeset_id",
            "ingredient_id",
            name=op.f("pk_changeset_ingredient_versions"),
        ),
        sa.UniqueConstraint(
            "ingredient_id",
            "version",
            name=op.f("uq_changeset_ingredient_versions_ingredient_id_version"),
        ),
    )
    op.execute(ADMIN_WRITES_DRAFTS)
    op.execute(ADMIN_MEMBERSHIP_RULES)
    op.execute(
        "CREATE TRIGGER changeset_ingredient_versions_admin_rules "
        "BEFORE INSERT OR UPDATE OR DELETE ON changeset_ingredient_versions "
        "FOR EACH ROW EXECUTE FUNCTION admin_membership_rules()"
    )
    # CREATE OR REPLACE keeps the owner and the EXECUTE grant.
    op.execute(PUBLISH_CHANGESET)
    op.execute(GRANTS)


def downgrade() -> None:
    op.execute(REVOKES)
    op.execute(PREVIOUS_PUBLISH)
    op.execute(
        "DROP TRIGGER changeset_ingredient_versions_admin_rules "
        "ON changeset_ingredient_versions"
    )
    op.execute(PREVIOUS_MEMBERSHIP)
    op.execute(PREVIOUS_WRITES_DRAFTS)
    op.drop_table("changeset_ingredient_versions")
    op.drop_index(
        "ix_ingredient_versions_ingredient_id_pending",
        table_name="ingredient_versions",
        postgresql_where=sa.text("status IN ('draft', 'in_review')"),
    )
    op.drop_constraint(
        op.f("ck_catalog_state_ingredients_source_known"),
        "catalog_state",
        type_="check",
    )
    op.drop_column("catalog_state", "ingredients_source")
