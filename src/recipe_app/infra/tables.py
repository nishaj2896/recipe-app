"""The database schema as SQLAlchemy Core tables (ADR-0005 rule 3).

Migrations own the real schema; these definitions must match them, and
tests/infra/test_migrations.py fails when they don't. Only the sync command
writes these tables (until ADR-0028 phase 3a).
"""

from collections.abc import Iterable
from enum import StrEnum

from sqlalchemy import (
    ARRAY,
    DDL,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.schema import SchemaItem

from recipe_app.domain.catalog import (
    MAX_ID_LENGTH,
    SLUG,
    Diet,
    IngredientClass,
    StapleKind,
)
from recipe_app.domain.content import (
    MAX_SERVES,
    MAX_STEP_LENGTH,
    MIN_SERVES,
)
from recipe_app.domain.nutrition_facts import Badge
from recipe_app.domain.recipe import (
    MAX_TOTAL_MINUTES,
    MAX_WAIT_MINUTES,
    MAX_WAIT_NOTE_LENGTH,
    MIN_WAIT_MINUTES,
)
from recipe_app.domain.tags import (
    MAX_ALIASES,
    MAX_COURSES,
    MAX_MOODS,
    MAX_PAIRINGS,
    MAX_WEATHER,
    Allergen,
    Course,
    Cuisine,
    Mood,
    Weather,
)
from recipe_app.domain.units import Unit

# The per-serving grams on recipes (ADR-0020 rule 5), in NutritionFacts order.
NUTRIENT_GRAMS = ("protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g")

NUTRITION_BADGES_ONE_EACH = (
    "NOT nutrition_badges @> ARRAY['high-protein', 'source-of-protein']::text[]"
    " AND NOT nutrition_badges @> ARRAY['high-fibre', 'source-of-fibre']::text[]"
)

# Every constraint gets a predictable name, so a later migration can drop it by name.
metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


def _one_of(column: str, values: Iterable[StrEnum]) -> str:
    """A CHECK that the column holds one of the enum's values."""
    listed = ", ".join(f"'{value.value}'" for value in values)
    return f"{column} IN ({listed})"


def _subset_of(column: str, values: Iterable[StrEnum], most: int) -> str:
    """A CHECK that a text[] column holds at most `most` of the enum's values."""
    listed = ", ".join(f"'{value.value}'" for value in values)
    return f"{column} <@ ARRAY[{listed}]::text[] AND cardinality({column}) <= {most}"


def _id_is_slug() -> CheckConstraint:
    # The same pattern the catalog loader enforces (ADR-0001 rule 2).
    return CheckConstraint(f"id ~ '^{SLUG.pattern}$'", name="id_slug")


def _name_not_blank() -> CheckConstraint:
    return CheckConstraint("btrim(name) <> ''", name="name_not_blank")


categories = Table(
    "categories",
    metadata,
    Column("id", String(MAX_ID_LENGTH), primary_key=True),
    Column("name", Text, nullable=False),
    Column("position", Integer, nullable=False),
    Column("retired", Boolean, nullable=False),
    # Checked at commit, so one sync can swap two categories' positions.
    UniqueConstraint("position", deferrable=True, initially="DEFERRED"),
    CheckConstraint("position > 0", name="position_positive"),
    _id_is_slug(),
    _name_not_blank(),
)

ingredients = Table(
    "ingredients",
    metadata,
    Column("id", String(MAX_ID_LENGTH), primary_key=True),
    Column("name", Text, nullable=False),
    # "class" is an SQL keyword, so the checks below quote it.
    Column("class", Text, nullable=False),
    Column("kind", Text),
    Column("diet", Text, nullable=False),
    Column("category_id", ForeignKey("categories.id"), nullable=False, index=True),
    Column("retired", Boolean, nullable=False),
    # ADR-0012 rule 2; the sync writes both on every run.
    Column(
        "allergens", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    ),
    Column("jain", Boolean, nullable=False, server_default=text("true")),
    # Its photo, like a recipe's (ADR-0021 rule 13); all set or all NULL.
    Column("image_version", String(12)),
    Column("image_sizes", ARRAY(SmallInteger)),
    Column("image_alt", Text),
    _id_is_slug(),
    _name_not_blank(),
    CheckConstraint(
        _subset_of("allergens", Allergen, len(Allergen)), name="allergens_known"
    ),
    CheckConstraint(
        "(image_version IS NULL) = (image_sizes IS NULL)"
        " AND (image_version IS NULL) = (image_alt IS NULL)",
        name="image_all_or_none",
    ),
    CheckConstraint(_one_of('"class"', IngredientClass), name="class_known"),
    CheckConstraint(_one_of("kind", StapleKind), name="kind_known"),
    CheckConstraint(_one_of("diet", Diet), name="diet_known"),
    # Staples have a kind and nothing else does (ADR-0002).
    CheckConstraint(
        f"(\"class\" = '{IngredientClass.STAPLE.value}') = (kind IS NOT NULL)",
        name="kind_iff_staple",
    ),
)

ingredient_search_terms = Table(
    "ingredient_search_terms",
    metadata,
    Column(
        "ingredient_id",
        ForeignKey("ingredients.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("position", SmallInteger, primary_key=True),
    Column("term", Text, nullable=False),
    CheckConstraint("position >= 0", name="position_not_negative"),
)

recipes = Table(
    "recipes",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("name", Text, nullable=False),
    Column("prep_minutes", Integer, nullable=False),
    Column("cook_minutes", Integer, nullable=False),
    # Generated by Postgres, so the time filter is a plain column (ADR rule 3).
    Column(
        "total_minutes",
        Integer,
        Computed("prep_minutes + cook_minutes", persisted=True),
        nullable=False,
    ),
    # Derived from the catalog; the sync recomputes both on every run (ADR rule 3).
    Column("diet", Text, nullable=False),
    Column("all_staples", Boolean, nullable=False),
    # Sum of recipe_ingredients.weight; also derived and recomputed (ADR-0007 rule 3).
    # NULL only between the migration that added it and the next sync.
    Column("core_weight", Integer),
    # What a cook needs (ADR-0008 rule 5). NULL only between the migration
    # that added them and the next sync; image_* are all set or all NULL.
    Column("serves", SmallInteger),
    # The photo (ADR-0021 rule 4): its version and widths name its files.
    Column("image_version", String(12)),
    Column("image_sizes", ARRAY(SmallInteger)),
    Column("image_alt", Text),
    # A long hands-off wait the times leave out (ADR-0009); both NULL for most.
    Column("wait_minutes", SmallInteger),
    Column("wait_note", Text),
    # Tags (ADR-0012 rule 1): NULL or empty until the content is tagged.
    Column("cuisine", Text),
    Column("courses", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")),
    Column("moods", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")),
    Column("weather", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")),
    Column(
        "also_known_as",
        ARRAY(Text),
        nullable=False,
        server_default=text("'{}'::text[]"),
    ),
    # Derived from the ingredients; the sync recomputes both (ADR-0012 rule 2).
    Column(
        "allergens", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    ),
    Column("jain", Boolean, nullable=False, server_default=text("false")),
    # Per serving, worked out by the sync from the nutrition files (ADR-0020
    # rule 5). NULL only between the migration that added them and the next
    # sync; all six are set or all NULL.
    Column("kcal", Integer),
    *(Column(name, Numeric(6, 1)) for name in NUTRIENT_GRAMS),
    Column(
        "nutrition_badges",
        ARRAY(Text),
        nullable=False,
        server_default=text("'{}'::text[]"),
    ),
    # Worked out with the rest; only the "Iron-rich" food rule reads it
    # (ADR-0020 rule 9). False while there is no nutrition.
    Column("iron_rich", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint("prep_minutes >= 0", name="prep_not_negative"),
    CheckConstraint("core_weight >= 0", name="core_weight_not_negative"),
    CheckConstraint("cook_minutes >= 0", name="cook_not_negative"),
    CheckConstraint(
        f"total_minutes BETWEEN 1 AND {MAX_TOTAL_MINUTES}", name="total_in_range"
    ),
    CheckConstraint(_one_of("diet", Diet), name="diet_known"),
    CheckConstraint(
        f"serves BETWEEN {MIN_SERVES} AND {MAX_SERVES}", name="serves_in_range"
    ),
    CheckConstraint(
        "(image_version IS NULL) = (image_sizes IS NULL)"
        " AND (image_version IS NULL) = (image_alt IS NULL)",
        name="image_all_or_none",
    ),
    CheckConstraint(
        f"wait_minutes BETWEEN {MIN_WAIT_MINUTES} AND {MAX_WAIT_MINUTES}",
        name="wait_in_range",
    ),
    CheckConstraint(
        f"length(wait_note) BETWEEN 1 AND {MAX_WAIT_NOTE_LENGTH}",
        name="wait_note_length",
    ),
    CheckConstraint(
        "(wait_minutes IS NULL) = (wait_note IS NULL)", name="wait_has_note"
    ),
    CheckConstraint(_one_of("cuisine", Cuisine), name="cuisine_known"),
    CheckConstraint(_subset_of("courses", Course, MAX_COURSES), name="courses_known"),
    CheckConstraint(_subset_of("moods", Mood, MAX_MOODS), name="moods_known"),
    CheckConstraint(_subset_of("weather", Weather, MAX_WEATHER), name="weather_known"),
    CheckConstraint(
        f"cardinality(also_known_as) <= {MAX_ALIASES}", name="aliases_count"
    ),
    CheckConstraint(
        _subset_of("allergens", Allergen, len(Allergen)), name="allergens_known"
    ),
    CheckConstraint(
        " AND ".join(f"(kcal IS NULL) = ({name} IS NULL)" for name in NUTRIENT_GRAMS),
        name="nutrition_all_or_none",
    ),
    CheckConstraint(
        " AND ".join(f"{name} >= 0" for name in ("kcal", *NUTRIENT_GRAMS)),
        name="nutrition_not_negative",
    ),
    CheckConstraint(
        _subset_of("nutrition_badges", Badge, 2), name="nutrition_badges_known"
    ),
    # At most one protein badge and one fibre badge (ADR-0020 rule 6).
    CheckConstraint(NUTRITION_BADGES_ONE_EACH, name="nutrition_badges_one_each"),
    _name_not_blank(),
    # The search's other way in: the few recipes any pantry can cook, in the
    # tier's order, so a page stops after `limit` rows instead of sorting.
    Index(
        "ix_recipes_all_staples",
        "total_minutes",
        "id",
        postgresql_where=text("all_staples"),
    ),
)

recipe_ingredients = Table(
    "recipe_ingredients",
    metadata,
    Column(
        "recipe_id",
        ForeignKey("recipes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # The order a cook gathers them in; cards keep it.
    Column("position", SmallInteger, primary_key=True),
    Column("ingredient_id", ForeignKey("ingredients.id"), nullable=False),
    # What a match on this ingredient is worth, by its class (ADR-0007 rule 3).
    Column("weight", SmallInteger),
    # The written amount, both NULL when the ingredient is to taste (ADR-0008).
    Column("amount", Numeric(9, 3)),
    Column("unit", Text),
    UniqueConstraint("recipe_id", "ingredient_id"),
    CheckConstraint("position >= 0", name="position_not_negative"),
    CheckConstraint("weight >= 0", name="weight_not_negative"),
    CheckConstraint("amount > 0", name="amount_positive"),
    CheckConstraint(_one_of("unit", Unit), name="unit_known"),
    CheckConstraint("(amount IS NULL) = (unit IS NULL)", name="amount_has_unit"),
    # The search's hot path: which recipes use any of these ingredients, and
    # what are they worth? Covering weight lets Postgres skip the table.
    Index(
        "ix_recipe_ingredients_ingredient_id_recipe_id",
        "ingredient_id",
        "recipe_id",
        postgresql_include=["weight"],
    ),
)

recipe_steps = Table(
    "recipe_steps",
    metadata,
    Column(
        "recipe_id",
        ForeignKey("recipes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # Cooking order, from 0; the screen numbers them from 1.
    Column("position", SmallInteger, primary_key=True),
    Column("text", Text, nullable=False),
    CheckConstraint("position >= 0", name="position_not_negative"),
    CheckConstraint(
        f"length(text) BETWEEN 1 AND {MAX_STEP_LENGTH}", name="text_length"
    ),
)

recipe_pairings = Table(
    "recipe_pairings",
    metadata,
    Column(
        "recipe_id",
        ForeignKey("recipes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # The order written: the screen shows them in it (ADR-0012 rule 8).
    Column("position", SmallInteger, primary_key=True),
    Column("paired_recipe_id", ForeignKey("recipes.id"), nullable=False),
    UniqueConstraint("recipe_id", "paired_recipe_id"),
    CheckConstraint(
        f"position BETWEEN 0 AND {MAX_PAIRINGS - 1}", name="position_in_range"
    ),
    CheckConstraint("paired_recipe_id <> recipe_id", name="not_itself"),
    # The foreign key's other side: checking a recipe is unreferenced reads it.
    Index("ix_recipe_pairings_paired_recipe_id", "paired_recipe_id"),
)

recipe_search_names = Table(
    "recipe_search_names",
    metadata,
    Column(
        "recipe_id",
        ForeignKey("recipes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # 0 is the name, then the aliases in the order written.
    Column("position", SmallInteger, primary_key=True),
    # A search key (normalization.search_key), so LIKE and pg_trgm compare
    # what the domain compares (ADR-0012 rule 10).
    Column("text", Text, nullable=False),
    CheckConstraint(f"position BETWEEN 0 AND {MAX_ALIASES}", name="position_in_range"),
    CheckConstraint("text <> ''", name="text_not_empty"),
    # Serves LIKE 'q%', LIKE '% q%' and the % similarity operator alike.
    Index(
        "ix_recipe_search_names_text_trgm",
        "text",
        postgresql_using="gin",
        postgresql_ops={"text": "gin_trgm_ops"},
    ),
)

# The trigram index needs pg_trgm; the migrations create it in their own
# step, and this does the same for metadata.create_all in tests.
_PG_TRGM = DDL("CREATE EXTENSION IF NOT EXISTS pg_trgm")  # type: ignore[no-untyped-call]
event.listen(metadata, "before_create", _PG_TRGM)

catalog_state = Table(
    "catalog_state",
    metadata,
    # Exactly one row: the catalog the data was last synced from.
    Column("singleton", Boolean, primary_key=True),
    Column("content_hash", String(64), nullable=False),
    Column("synced_at", DateTime(timezone=True), nullable=False),
    # The commit the files were synced from (ADR-0028 rule 7), so the nightly
    # check compares a restored dump with the data that was deployed, not with
    # a newer main. NULL when the sync ran outside a built image.
    Column("data_revision", String(40)),
    # Where the read model's recipes come from (ADR-0028 phase 3a): 'git'
    # while `db sync` writes them from the files, 'database' once the flip
    # hands them to the publisher. publish_changeset() refuses under 'git'.
    Column("recipes_source", Text, nullable=False, server_default=text("'git'")),
    # The same switch for the catalog (ADR-0028 phase 3b): publish_changeset()
    # refuses a changeset with ingredient versions under 'git'.
    Column("ingredients_source", Text, nullable=False, server_default=text("'git'")),
    CheckConstraint("singleton", name="one_row"),
    CheckConstraint(
        "recipes_source IN ('git', 'database')", name="recipes_source_known"
    ),
    CheckConstraint(
        "ingredients_source IN ('git', 'database')", name="ingredients_source_known"
    ),
    CheckConstraint("data_revision ~ '^[0-9a-f]{40}$'", name="data_revision_sha"),
)

# ---------------------------------------------------------------------------
# The authoring side (ADR-0028 rule 2). Every change to a recipe or an
# ingredient is a new, immutable version holding the whole document; the
# tables above are the read model the API serves, written from the published
# versions. Until the flip (phase 3a), `db sync` is the only writer here too:
# it records each changed document from the files as a published version.

VERSION_STATUSES = ("draft", "in_review", "published", "superseded", "rejected")
HEAD_STATUSES = ("live", "retired")


def _status(values: Iterable[str]) -> CheckConstraint:
    listed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"status IN ({listed})", name="status_known")


def _version_columns() -> list[SchemaItem]:
    return [
        Column("version", Integer, primary_key=True),
        # The whole document; never changed once the version leaves draft.
        Column("document", JSONB, nullable=False),
        Column("schema_version", SmallInteger, nullable=False),
        # documents.digest() of the document, hex.
        Column("sha256", String(64), nullable=False),
        Column("status", Text, nullable=False),
        # The published version this one was edited from; NULL for a first.
        Column("based_on", Integer),
        Column("author", Text, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("publisher", Text),
        Column("published_at", DateTime(timezone=True)),
        _status(VERSION_STATUSES),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        CheckConstraint(
            "(status IN ('published', 'superseded')) = (published_at IS NOT NULL)",
            name="published_at_when_published",
        ),
    ]


recipe_heads = Table(
    "recipe_heads",
    metadata,
    Column("id", Uuid, primary_key=True),
    # Where the mirror writes it (ADR-0028 rule 7): data/recipes/<file>, at
    # this place in the file, from 0.
    Column("file", Text, nullable=False),
    Column("position", Integer, nullable=False),
    Column("published_version", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    _status(HEAD_STATUSES),
    CheckConstraint("file ~ '^[a-z0-9-]+\\.toml$'", name="file_name"),
    CheckConstraint("position >= 0", name="position_not_negative"),
    UniqueConstraint("file", "position", deferrable=True, initially="DEFERRED"),
)

recipe_versions = Table(
    "recipe_versions",
    metadata,
    Column(
        "recipe_id", ForeignKey("recipe_heads.id"), primary_key=True, nullable=False
    ),
    *_version_columns(),
    # At most one published version per recipe.
    Index(
        "ix_recipe_versions_recipe_id_published",
        "recipe_id",
        unique=True,
        postgresql_where=text("status = 'published'"),
    ),
    # At most one unpublished edit per recipe, so two changesets never race to
    # replace the same published version.
    Index(
        "ix_recipe_versions_recipe_id_pending",
        "recipe_id",
        unique=True,
        postgresql_where=text("status IN ('draft', 'in_review')"),
    ),
)

ingredient_heads = Table(
    "ingredient_heads",
    metadata,
    Column("id", String(MAX_ID_LENGTH), primary_key=True),
    # Its place among the [[ingredient]] tables of the catalog file, from 0.
    Column("position", Integer, nullable=False),
    Column("published_version", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    _status(HEAD_STATUSES),
    CheckConstraint("position >= 0", name="position_not_negative"),
    UniqueConstraint("position", deferrable=True, initially="DEFERRED"),
)

ingredient_versions = Table(
    "ingredient_versions",
    metadata,
    Column(
        "ingredient_id",
        ForeignKey("ingredient_heads.id"),
        primary_key=True,
        nullable=False,
    ),
    *_version_columns(),
    Index(
        "ix_ingredient_versions_ingredient_id_published",
        "ingredient_id",
        unique=True,
        postgresql_where=text("status = 'published'"),
    ),
    # At most one unpublished edit per ingredient, as for recipes.
    Index(
        "ix_ingredient_versions_ingredient_id_pending",
        "ingredient_id",
        unique=True,
        postgresql_where=text("status IN ('draft', 'in_review')"),
    ),
)

# Append-only: a trigger refuses UPDATE and DELETE (the migration creates it).
# The table owner could still drop the trigger, so the tamper-evident copy is
# the nightly dump under Object Lock (ADR-0028 rule 2).
audit_log = Table(
    "audit_log",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("actor", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("entity", Text, nullable=False),
    Column("entity_id", Text, nullable=False),
    Column("version", Integer),
    Column("before_sha256", String(64)),
    Column("after_sha256", String(64)),
    Column("detail", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    CheckConstraint(
        "entity IN ('recipe', 'ingredient', 'changeset')", name="entity_known"
    ),
    Index("ix_audit_log_entity_entity_id", "entity", "entity_id"),
)

# One row per publish (ADR-0028 rule 6): API instances read the rows past the
# last one they saw and reload only what changed.
publish_log = Table(
    "publish_log",
    metadata,
    Column("counter", BigInteger, Identity(always=True), primary_key=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("actor", Text, nullable=False),
    Column("recipe_ids", ARRAY(Uuid), nullable=False),
    Column("ingredient_ids", ARRAY(Text), nullable=False),
    Column("content_hash", String(64), nullable=False),
)

CHANGESET_STATUSES = ("open", "submitted", "withdrawn", "published")

# A named group of drafts that is checked, reviewed and (from phase 3a)
# published together (ADR-0028 rule 3).
changesets = Table(
    "changesets",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=text("gen_random_uuid()")),
    Column("title", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("author", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("submitted_at", DateTime(timezone=True)),
    # The last check's report, when it ran, and the hash of the version
    # hashes it checked (stale once any member changes).
    Column("report", JSONB),
    Column("checked_at", DateTime(timezone=True)),
    Column("checked_hash", String(64)),
    # The digest of the report's looser lines; ticks count only against it.
    Column("looser_digest", String(64)),
    _status(CHANGESET_STATUSES),
    CheckConstraint("char_length(btrim(title)) BETWEEN 1 AND 120", name="title_length"),
    CheckConstraint(
        "status NOT IN ('submitted', 'published') OR submitted_at IS NOT NULL",
        name="submitted_at_when_submitted",
    ),
    CheckConstraint(
        "(report IS NULL) = (checked_at IS NULL) "
        "AND (report IS NULL) = (checked_hash IS NULL)",
        name="report_complete",
    ),
    CheckConstraint(
        "checked_hash ~ '^[0-9a-f]{64}$' AND looser_digest ~ '^[0-9a-f]{64}$'",
        name="hashes_hex",
    ),
    Index("ix_changesets_status_updated_at", "status", text("updated_at DESC")),
)

changeset_versions = Table(
    "changeset_versions",
    metadata,
    Column("changeset_id", ForeignKey("changesets.id"), primary_key=True),
    Column("recipe_id", Uuid, primary_key=True),
    Column("version", Integer, nullable=False),
    # Discarding a draft takes it out of its changeset.
    ForeignKeyConstraint(
        ["recipe_id", "version"],
        ["recipe_versions.recipe_id", "recipe_versions.version"],
        ondelete="CASCADE",
    ),
    # A version belongs to one changeset.
    UniqueConstraint("recipe_id", "version"),
)

# The ingredient versions of a changeset (ADR-0028 phase 3b). A changeset may
# hold recipe and ingredient versions together.
changeset_ingredient_versions = Table(
    "changeset_ingredient_versions",
    metadata,
    Column("changeset_id", ForeignKey("changesets.id"), primary_key=True),
    Column("ingredient_id", String(MAX_ID_LENGTH), primary_key=True),
    Column("version", Integer, nullable=False),
    # Discarding a draft takes it out of its changeset.
    ForeignKeyConstraint(
        ["ingredient_id", "version"],
        ["ingredient_versions.ingredient_id", "ingredient_versions.version"],
        ondelete="CASCADE",
    ),
    # A version belongs to one changeset.
    UniqueConstraint("ingredient_id", "version"),
)

# Append-only (a trigger refuses UPDATE and DELETE): a reviewer's tick on one
# looser line, valid only while the changeset's looser digest is unchanged.
changeset_ticks = Table(
    "changeset_ticks",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("changeset_id", ForeignKey("changesets.id"), nullable=False),
    # "<recipe id>:<rule>", as the report names the line.
    Column("line", Text, nullable=False),
    Column("looser_digest", String(64), nullable=False),
    Column("actor", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("reason", Text, nullable=False),
    CheckConstraint("looser_digest ~ '^[0-9a-f]{64}$'", name="looser_digest_hex"),
    UniqueConstraint("changeset_id", "line", "looser_digest"),
)


PUBLISH_REQUEST_STATUSES = ("pending", "running", "published", "refused")

# What the admin hands the publisher (ADR-0028 rule 4): a changeset id and who
# asked. The admin may only insert pending requests; the publisher job alone
# moves them on and records the outcome.
publish_requests = Table(
    "publish_requests",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=text("gen_random_uuid()")),
    Column("changeset_id", ForeignKey("changesets.id"), nullable=False),
    Column("requested_by", Text, nullable=False),
    Column("requested_at", DateTime(timezone=True), nullable=False),
    # Required when the person asking wrote part of the change (the owner's
    # one-person-team exception, decision D4); empty otherwise.
    Column("reason", Text, nullable=False, server_default=text("''")),
    Column("status", Text, nullable=False, server_default=text("'pending'")),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    # Why it was refused, or what was published, in words for the admin.
    Column("outcome", Text),
    Column("publish_counter", ForeignKey("publish_log.counter")),
    _status(PUBLISH_REQUEST_STATUSES),
    CheckConstraint("char_length(reason) <= 600", name="reason_length"),
    CheckConstraint(
        "(status = 'published') = (publish_counter IS NOT NULL)",
        name="counter_when_published",
    ),
    CheckConstraint(
        "(status IN ('published', 'refused')) = (finished_at IS NOT NULL)",
        name="finished_when_done",
    ),
    # One request in flight per changeset.
    Index(
        "ix_publish_requests_changeset_id_in_flight",
        "changeset_id",
        unique=True,
        postgresql_where=text("status IN ('pending', 'running')"),
    ),
    Index("ix_publish_requests_status_requested_at", "status", "requested_at"),
)
