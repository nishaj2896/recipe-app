"""The Task 2 gate, part 1: migrations go up and down cleanly (ADR-0005 rule 3)."""

import asyncio
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from recipe_app.infra.tables import metadata

ALEMBIC_INI = Path(__file__).parents[2] / "alembic.ini"
TABLES = {
    "alembic_version",
    "categories",
    "ingredients",
    "ingredient_search_terms",
    "recipes",
    "recipe_ingredients",
    "recipe_steps",
    "recipe_pairings",
    "recipe_search_names",
    "catalog_state",
    # The authoring side (ADR-0028).
    "recipe_heads",
    "recipe_versions",
    "ingredient_heads",
    "ingredient_versions",
    "audit_log",
    "publish_log",
    "publish_requests",
    "changesets",
    "changeset_versions",
    "changeset_ingredient_versions",
    "changeset_ticks",
}


def alembic_config(url: str) -> Config:
    config = Config(ALEMBIC_INI)
    config.attributes["url"] = url
    # Leave pytest's logging alone; env.py would otherwise reconfigure it.
    config.attributes["configure_logger"] = False
    return config


def table_names(url: str) -> set[str]:
    async def read() -> set[str]:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection:
                return await connection.run_sync(
                    lambda sync: set(inspect(sync).get_table_names())
                )
        finally:
            await engine.dispose()

    return asyncio.run(read())


# Every constraint, index and column as Postgres itself prints it, so a changed
# CHECK expression, index or generated column shows up even when its name stays
# the same.
SCHEMA_OBJECTS = text(
    """
    SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
    FROM pg_constraint
    WHERE connamespace = 'public'::regnamespace
    UNION ALL
    SELECT tablename, indexname, indexdef
    FROM pg_indexes
    WHERE schemaname = 'public'
    UNION ALL
    SELECT table_name, column_name, concat_ws(
        ' ', data_type, character_maximum_length, is_nullable,
        column_default, generation_expression
    )
    FROM information_schema.columns
    WHERE table_schema = 'public'
    """
)


def schema_objects(url: str) -> set[tuple[str, str, str]]:
    async def read() -> set[tuple[str, str, str]]:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(SCHEMA_OBJECTS)
                return {(table, name, definition) for table, name, definition in rows}
        finally:
            await engine.dispose()

    return asyncio.run(read())


def create_all(url: str) -> None:
    async def create() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(metadata.create_all)
        finally:
            await engine.dispose()

    asyncio.run(create())


def test_migrations_go_up_down_and_up_again(empty_database_url: str) -> None:
    config = alembic_config(empty_database_url)

    command.upgrade(config, "head")
    assert table_names(empty_database_url) == TABLES

    command.downgrade(config, "base")
    assert table_names(empty_database_url) == {"alembic_version"}

    command.upgrade(config, "head")
    assert table_names(empty_database_url) == TABLES


def test_tables_py_matches_the_migrations(empty_database_url: str) -> None:
    """Fails when someone edits tables.py and forgets the migration, or the reverse."""
    config = alembic_config(empty_database_url)
    command.upgrade(config, "head")

    command.check(config)  # raises if autogenerate would write anything


def test_constraints_indexes_and_columns_match_tables_py(
    make_empty_database: Callable[[], str],
) -> None:
    """Catches what command.check can't, such as a CHECK whose expression changed."""
    migrated, created = make_empty_database(), make_empty_database()
    command.upgrade(alembic_config(migrated), "head")
    create_all(created)

    from_migrations = {
        row for row in schema_objects(migrated) if row[0] != "alembic_version"
    }
    assert from_migrations == schema_objects(created)


def test_a_migration_behind_a_held_lock_gives_up(empty_database_url: str) -> None:
    """ADR-0013 rule 9 (issue #30): a migration waits 5 s for a lock, not forever.

    Waiting in the lock queue, an ALTER TABLE would make every query behind it
    wait too, which takes the API down with it.
    """
    config = alembic_config(empty_database_url)
    command.upgrade(config, "head")
    locked, release = threading.Event(), threading.Event()

    async def hold() -> None:
        engine = create_async_engine(empty_database_url)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text("LOCK TABLE alembic_version IN ACCESS EXCLUSIVE MODE")
                )
                locked.set()
                await asyncio.to_thread(release.wait, 30)
        finally:
            await engine.dispose()

    holder = threading.Thread(target=asyncio.run, args=(hold(),))
    holder.start()
    try:
        assert locked.wait(10)
        started = time.monotonic()
        with pytest.raises(DBAPIError) as caught:
            command.downgrade(config, "-1")
        waited = time.monotonic() - started
    finally:
        release.set()
        holder.join()

    assert getattr(caught.value.orig, "sqlstate", None) == "55P03"
    assert 4.5 < waited < 15


def test_every_migration_imports_outside_a_migration_run() -> None:
    # `alembic heads` and `alembic history` import each revision without a
    # migration context, so a revision may not call `op` at import time.
    command.heads(alembic_config("postgresql+psycopg://unused/unused"))
    command.history(alembic_config("postgresql+psycopg://unused/unused"))
