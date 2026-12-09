"""What the database itself enforces about drafts and changesets (ADR-0028
phase 2, part 2), whatever the admin's code does."""

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from tests.databases import admin, migrate

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 9, 17, 0, tzinfo=UTC)
HASH = "a" * 64
OTHER_HASH = "b" * 64

# The production logins (ADR-0024 rule 7, ADR-0028 rule 5), created as
# NOLOGIN roles before the migrations run so their grants apply. Roles are
# cluster-wide, so a second creation is ignored.
ROLES = """
DO $$
BEGIN
    CREATE ROLE {name} NOLOGIN;
EXCEPTION WHEN duplicate_object THEN NULL;
END
$$
"""


@pytest.fixture
def database_url(make_empty_database: Callable[[], str]) -> str:
    url = make_empty_database()
    for name in ("recipe_admin", "recipe_api"):
        asyncio.run(admin(url, ROLES.format(name=name)))
    # As in production: the API reads every new table by default (ADR-0024
    # rule 7), so the migration must take the new ones away again.
    asyncio.run(
        admin(
            url,
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT ON TABLES TO recipe_api",
        )
    )
    migrate(url)
    # The admin's phase 2 reads, granted once by the owner (ADR-0028 rule 5).
    asyncio.run(
        admin(
            url,
            "GRANT SELECT ON recipe_heads, recipe_versions, ingredient_heads, "
            "ingredient_versions, audit_log, publish_log, categories TO recipe_admin",
        )
    )
    return url


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url)
    yield engine
    await engine.dispose()


async def run(
    engine: AsyncEngine, sql: str, role: str | None = None, **values: Any
) -> Any:
    async with engine.begin() as connection:
        if role:
            await connection.execute(text(f"SET LOCAL ROLE {role}"))
        return await connection.execute(text(sql), values)


async def published_recipe(engine: AsyncEngine) -> UUID:
    """A recipe with a published v1, as `db sync` writes it."""
    recipe = uuid4()
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO recipe_heads VALUES "
                "(:id, 'some-file.toml', 0, 1, 'live', :now)"
            ),
            {"id": recipe, "now": NOW},
        )
        await insert_version(connection, recipe, 1, "published")
    return recipe


async def insert_version(
    connection: AsyncConnection, recipe: UUID, version: int, status: str
) -> None:
    published = status in ("published", "superseded")
    await connection.execute(
        text(
            "INSERT INTO recipe_versions (recipe_id, version, document, "
            "schema_version, sha256, status, based_on, author, created_at, "
            "publisher, published_at) VALUES (:recipe, :version, '{}', 1, :hash, "
            ":status, :based_on, 'someone', :now, :publisher, :published_at)"
        ),
        {
            "recipe": recipe,
            "version": version,
            "hash": HASH,
            "status": status,
            "based_on": version - 1 or None,
            "now": NOW,
            "publisher": "someone" if published else None,
            "published_at": NOW if published else None,
        },
    )


async def as_admin_add_draft(engine: AsyncEngine, recipe: UUID) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("SET LOCAL ROLE recipe_admin"))
        await insert_version(connection, recipe, 2, "draft")


async def new_changeset(engine: AsyncEngine, role: str | None = "recipe_admin") -> UUID:
    row = await run(
        engine,
        "INSERT INTO changesets (title, status, author, created_at, updated_at) "
        "VALUES ('Audit follow-ups', 'open', 'owner', :now, :now) RETURNING id",
        role,
        now=NOW,
    )
    return UUID(str(row.scalar_one()))


async def test_the_admin_writes_drafts_and_changesets(engine: AsyncEngine) -> None:
    recipe = await published_recipe(engine)
    await as_admin_add_draft(engine, recipe)
    changeset = await new_changeset(engine)
    await run(
        engine,
        "INSERT INTO changeset_versions VALUES (:c, :r, 2)",
        "recipe_admin",
        c=changeset,
        r=recipe,
    )
    await run(
        engine,
        'UPDATE recipe_versions SET document = \'{"name": "x"}\', sha256 = :h '
        "WHERE recipe_id = :r AND version = 2",
        "recipe_admin",
        h=OTHER_HASH,
        r=recipe,
    )
    await run(
        engine,
        "UPDATE recipe_versions SET status = 'in_review' "
        "WHERE recipe_id = :r AND version = 2",
        "recipe_admin",
        r=recipe,
    )
    await run(
        engine,
        "UPDATE changesets SET status = 'submitted', submitted_at = :now WHERE id = :c",
        "recipe_admin",
        now=NOW,
        c=changeset,
    )
    await run(
        engine,
        "INSERT INTO changeset_ticks (changeset_id, line, looser_digest, actor, at, "
        "reason) VALUES (:c, 'r:diet', :h, 'owner', :now, 'standard')",
        "recipe_admin",
        c=changeset,
        h=HASH,
        now=NOW,
    )
    await run(
        engine,
        "INSERT INTO audit_log (at, actor, action, entity, entity_id) "
        "VALUES (:now, 'owner', 'submit', 'changeset', :c)",
        "recipe_admin",
        now=NOW,
        c=str(changeset),
    )


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        # It can't create anything but a draft.
        (
            "INSERT INTO recipe_versions (recipe_id, version, document, "
            "schema_version, sha256, status, author, created_at, publisher, "
            "published_at) VALUES (:r, 3, '{}', 1, :h, 'published', 'x', :now, "
            "'x', :now)",
            "may only create drafts",
        ),
        # Nor touch a published version, even to change its status.
        (
            "UPDATE recipe_versions SET status = 'superseded' "
            "WHERE recipe_id = :r AND version = 1",
            "may only change drafts",
        ),
        # Nor publish a draft.
        (
            "UPDATE recipe_versions SET status = 'published', publisher = 'x', "
            "published_at = :now WHERE recipe_id = :r AND version = 2",
            "permission denied",
        ),
        # Nor rewrite who wrote a draft.
        (
            "UPDATE recipe_versions SET author = 'someone else' "
            "WHERE recipe_id = :r AND version = 2",
            "permission denied",
        ),
        # Nor write the read model the public API serves.
        ("DELETE FROM recipes", "permission denied"),
        ("UPDATE recipe_heads SET published_version = 2", "permission denied"),
    ],
)
async def test_the_admin_cannot_publish_or_touch_published_data(
    engine: AsyncEngine, sql: str, message: str
) -> None:
    recipe = await published_recipe(engine)
    await as_admin_add_draft(engine, recipe)
    with pytest.raises(DBAPIError, match=message):
        await run(engine, sql, "recipe_admin", r=recipe, h=HASH, now=NOW)


async def test_a_draft_cannot_skip_review(engine: AsyncEngine) -> None:
    """Not even the owner can move a draft straight to published: from phase
    3a only the publisher does, from in_review (ADR-0028 rule 4)."""
    recipe = await published_recipe(engine)
    await as_admin_add_draft(engine, recipe)
    with pytest.raises(DBAPIError, match="can't be moved to published"):
        await run(
            engine,
            "UPDATE recipe_versions SET status = 'published', publisher = 'x', "
            "published_at = :now WHERE recipe_id = :r AND version = 2",
            r=recipe,
            now=NOW,
        )


async def test_a_recipe_has_at_most_one_pending_edit(engine: AsyncEngine) -> None:
    recipe = await published_recipe(engine)
    await as_admin_add_draft(engine, recipe)
    with pytest.raises(DBAPIError, match="ix_recipe_versions_recipe_id_pending"):
        async with engine.begin() as connection:
            await insert_version(connection, recipe, 3, "draft")


async def test_discarding_a_draft_takes_it_out_of_its_changeset(
    engine: AsyncEngine,
) -> None:
    recipe = await published_recipe(engine)
    await as_admin_add_draft(engine, recipe)
    changeset = await new_changeset(engine)
    await run(
        engine,
        "INSERT INTO changeset_versions VALUES (:c, :r, 2)",
        "recipe_admin",
        c=changeset,
        r=recipe,
    )
    await run(
        engine,
        "DELETE FROM recipe_versions WHERE recipe_id = :r AND version = 2",
        "recipe_admin",
        r=recipe,
    )
    left = await run(engine, "SELECT count(*) FROM changeset_versions")
    assert left.scalar_one() == 0


async def test_ticks_are_append_only(engine: AsyncEngine) -> None:
    changeset = await new_changeset(engine)
    await run(
        engine,
        "INSERT INTO changeset_ticks (changeset_id, line, looser_digest, actor, at, "
        "reason) VALUES (:c, 'r:diet', :h, 'owner', :now, '')",
        c=changeset,
        h=HASH,
        now=NOW,
    )
    for sql in (
        "UPDATE changeset_ticks SET reason = 'x'",
        "DELETE FROM changeset_ticks",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            await run(engine, sql)


async def test_a_submitted_changeset_records_when(engine: AsyncEngine) -> None:
    changeset = await new_changeset(engine)
    with pytest.raises(DBAPIError, match="submitted_at_when_submitted"):
        await run(
            engine,
            "UPDATE changesets SET status = 'submitted' WHERE id = :c",
            c=changeset,
        )


async def test_the_public_api_cannot_read_changesets(engine: AsyncEngine) -> None:
    await new_changeset(engine, role=None)
    with pytest.raises(DBAPIError, match="permission denied"):
        await run(engine, "SELECT * FROM changesets", "recipe_api")
