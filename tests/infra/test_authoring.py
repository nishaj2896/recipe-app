"""The authoring side recorded by `db sync` (ADR-0028 phase 1)."""

import copy
import shutil
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.infra import tables
from recipe_app.infra.authoring import GIT_IMPORT, compare_with_files, read_published
from recipe_app.infra.canonical_toml import format_recipe_file
from recipe_app.infra.data import load_nutrition
from recipe_app.infra.database import create_engine
from recipe_app.infra.documents import Documents, export_files, load_documents
from recipe_app.infra.sync import SyncError, sync
from tests.domain.factories import DATA_DIR

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


@pytest.fixture(scope="module")
def documents() -> Documents:
    return load_documents(DATA_DIR)


@pytest.fixture
async def engine(migrated_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(migrated_database_url)
    yield engine
    await engine.dispose()


async def run_sync(
    engine: AsyncEngine,
    catalog: IngredientCatalog,
    book: RecipeBook,
    documents: Documents,
    now: datetime = NOW,
) -> tuple[int, int]:
    report = await sync(
        engine,
        catalog,
        book.recipes,
        now=now,
        content=book.content,
        documents=documents,
    )
    return report.new_recipe_versions, report.new_ingredient_versions


async def scalar(engine: AsyncEngine, statement: Any) -> Any:
    async with engine.connect() as connection:
        return await connection.scalar(statement)


async def test_first_sync_imports_every_document_as_version_one(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    assert await run_sync(engine, real_catalog, seed_book, documents) == (
        len(documents.recipes),
        len(documents.ingredients),
    )

    versions = tables.recipe_versions
    assert await scalar(engine, select(func.count()).select_from(versions)) == len(
        documents.recipes
    )
    assert await scalar(engine, select(func.max(versions.c.version))) == 1
    assert (
        await scalar(
            engine, select(func.count()).where(versions.c.author != GIT_IMPORT)
        )
        == 0
    )
    assert await scalar(
        engine,
        select(func.count())
        .select_from(tables.audit_log)
        .where(tables.audit_log.c.action == "import"),
    ) == len(documents.recipes) + len(documents.ingredients)
    assert (
        await scalar(engine, select(func.count()).select_from(tables.publish_log)) == 1
    )


async def test_files_exported_from_the_database_match_the_data_files(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    """ADR-0028 rule 10: the database gives back the files, byte for byte."""
    await run_sync(engine, real_catalog, seed_book, documents)

    async with engine.connect() as connection:
        exported = export_files(await read_published(connection))

    recipe_files = {
        f"recipes/{path.name}" for path in (DATA_DIR / "recipes").glob("*.toml")
    }
    assert {name for name in exported if name.startswith("recipes/")} == recipe_files
    for name, written in exported.items():
        assert written == (DATA_DIR / name).read_text(encoding="utf-8"), name


async def test_a_second_sync_of_the_same_files_writes_no_versions(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    await run_sync(engine, real_catalog, seed_book, documents)
    assert await run_sync(engine, real_catalog, seed_book, documents, LATER) == (0, 0)
    assert (
        await scalar(engine, select(func.count()).select_from(tables.publish_log)) == 1
    )


async def test_a_changed_document_gets_a_new_version_and_supersedes_the_old(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    await run_sync(engine, real_catalog, seed_book, documents)
    first = documents.recipes[0]
    edited = copy.deepcopy(dict(first.document))
    edited["prep_minutes"] = int(edited["prep_minutes"]) + 5
    changed = replace(
        documents,
        recipes=[replace(first, document=edited), *documents.recipes[1:]],
    )

    assert await run_sync(engine, real_catalog, seed_book, changed, LATER) == (1, 0)

    versions = tables.recipe_versions
    async with engine.connect() as connection:
        rows = (
            await connection.execute(
                select(versions.c.version, versions.c.status, versions.c.based_on)
                .where(versions.c.recipe_id == first.id)
                .order_by(versions.c.version)
            )
        ).all()
        head = await connection.scalar(
            select(tables.recipe_heads.c.published_version).where(
                tables.recipe_heads.c.id == first.id
            )
        )
        entry = (
            await connection.execute(
                select(tables.audit_log).where(tables.audit_log.c.action == "publish")
            )
        ).one()
        published = await read_published(connection)
    assert [tuple(row) for row in rows] == [
        (1, "superseded", None),
        (2, "published", 1),
    ]
    assert head == 2
    assert entry.entity_id == first.id
    assert entry.version == 2
    assert entry.before_sha256 != entry.after_sha256
    assert next(r for r in published.recipes if r.id == first.id).document == edited


async def test_a_moved_recipe_keeps_its_version(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    """Moving a recipe within the files is placement, not a new version."""
    await run_sync(engine, real_catalog, seed_book, documents)
    first, second = documents.recipes[0], documents.recipes[1]
    assert first.file == second.file
    swapped = replace(
        documents,
        recipes=[
            replace(first, position=second.position),
            replace(second, position=first.position),
            *documents.recipes[2:],
        ],
    )

    assert await run_sync(engine, real_catalog, seed_book, swapped, LATER) == (0, 0)
    assert (
        await scalar(
            engine,
            select(tables.recipe_heads.c.position).where(
                tables.recipe_heads.c.id == first.id
            ),
        )
        == second.position
    )


async def test_a_published_version_cannot_be_changed_or_deleted(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    await run_sync(engine, real_catalog, seed_book, documents)
    versions = tables.recipe_versions
    one = versions.c.recipe_id == documents.recipes[0].id

    for statement in (
        update(versions).where(one).values(document={"tampered": True}),
        update(versions).where(one).values(author="someone else"),
        delete(versions).where(one),
    ):
        with pytest.raises(DBAPIError, match="can't be"):
            async with engine.begin() as connection:
                await connection.execute(statement)


async def test_a_version_status_only_moves_forward(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    """A published version can't be demoted to draft and then edited or deleted."""
    await run_sync(engine, real_catalog, seed_book, documents)
    first = documents.recipes[0]
    edited = copy.deepcopy(dict(first.document))
    edited["prep_minutes"] = int(edited["prep_minutes"]) + 5
    changed = replace(
        documents, recipes=[replace(first, document=edited), *documents.recipes[1:]]
    )
    await run_sync(engine, real_catalog, seed_book, changed, LATER)
    versions = tables.recipe_versions
    mine = versions.c.recipe_id == first.id
    v1, v2 = mine & (versions.c.version == 1), mine & (versions.c.version == 2)

    for statement, message in (
        (update(versions).where(v2).values(status="draft", published_at=None), "moved"),
        (
            update(versions).where(v2).values(status="in_review", published_at=None),
            "moved",
        ),
        (update(versions).where(v1).values(status="published"), "moved"),
        (update(versions).where(v2).values(publisher="someone else"), "publisher"),
        (update(versions).where(v2).values(published_at=NOW), "publisher"),
    ):
        with pytest.raises(DBAPIError, match=message):
            async with engine.begin() as connection:
                await connection.execute(statement)

    # A delete after an attempted demotion still finds a published row.
    with pytest.raises(DBAPIError, match="can't be deleted"):
        async with engine.begin() as connection:
            await connection.execute(delete(versions).where(v2))
    assert await scalar(engine, select(versions.c.status).where(v2)) == "published"


async def test_check_names_a_document_deleted_from_the_files(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
    tmp_path: Path,
) -> None:
    """Ids are never removed (ADR-0001 rule 2): a recipe gone from the files is
    reported by name, not silently forgotten."""
    await run_sync(engine, real_catalog, seed_book, documents)
    data = tmp_path / "data"
    shutil.copytree(DATA_DIR, data)
    first = documents.recipes[0]
    path = data / "recipes" / first.file
    kept = [r.document for r in documents.recipes if r.file == first.file][1:]
    names = {r.id: str(r.document["name"]) for r in documents.recipes}
    path.write_text(format_recipe_file(kept, names), encoding="utf-8")

    async with engine.connect() as connection:
        problems = await compare_with_files(connection, data)

    assert f"recipe {first.id}: only in the database" in problems
    assert f"recipes/{first.file}: differs from the database export" in problems


async def test_the_audit_log_is_append_only(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    await run_sync(engine, real_catalog, seed_book, documents)
    log = tables.audit_log

    for statement in (
        update(log).values(actor="someone else"),
        delete(log),
        text("TRUNCATE audit_log"),
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            async with engine.begin() as connection:
                await connection.execute(statement)


async def test_once_recipes_live_in_the_database_sync_reads_the_published_ones(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    """ADR-0028 phase 3a: after the flip, data/recipes is no longer read. The
    sync recomputes the read model from the published versions and writes
    no recipe version, whatever the files say."""
    await run_sync(engine, real_catalog, seed_book, documents)
    first = documents.recipes[0]
    before = int(first.document["prep_minutes"])
    edited = copy.deepcopy(dict(first.document))
    edited["prep_minutes"] = before + 5
    published = replace(
        documents,
        recipes=[replace(first, document=edited), *documents.recipes[1:]],
    )
    # v2 published (as a publish would), while the read model still has v1.
    await run_sync(engine, real_catalog, seed_book, published, LATER)
    prep = select(tables.recipes.c.prep_minutes).where(tables.recipes.c.id == first.id)
    assert await scalar(engine, prep) == before

    async with engine.begin() as connection:
        await connection.execute(
            update(tables.catalog_state).values(recipes_source="database")
        )
    kcal = select(func.count()).where(tables.recipes.c.kcal.is_not(None))
    with_numbers = await scalar(engine, kcal)
    assert with_numbers > 1000
    # Without the nutrition tables it would blank every recipe's numbers.
    with pytest.raises(SyncError, match="nutrition tables"):
        await sync(
            engine,
            real_catalog,
            seed_book.recipes,
            now=LATER + timedelta(hours=1),
            content=seed_book.content,
            documents=documents,
        )
    # The files (and the documents read from them) still say v1.
    report = await sync(
        engine,
        real_catalog,
        seed_book.recipes,
        now=LATER + timedelta(hours=1),
        content=seed_book.content,
        documents=documents,
        nutrition=load_nutrition(DATA_DIR),
    )

    assert report.recipes_source == "database"
    assert (report.new_recipe_versions, report.new_ingredient_versions) == (0, 0)
    assert await scalar(engine, prep) == before + 5
    # The recomputed rows keep their nutrition (it went NULL before the fix).
    assert await scalar(engine, kcal) == with_numbers
    async with engine.connect() as connection:
        assert await compare_with_files(connection, DATA_DIR, recipes=False) == []
        assert f"recipe {first.id}: document or place differs" in (
            await compare_with_files(connection, DATA_DIR)
        )


async def test_a_sync_that_would_lose_nutrition_changes_nothing(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    """The guard for the database-mode bug: fewer recipes with nutrition
    after a sync than before rolls it back."""
    await run_sync(engine, real_catalog, seed_book, documents)
    kcal = select(func.count()).where(tables.recipes.c.kcal.is_not(None))
    before = await scalar(engine, kcal)
    blank = [replace(recipe, nutrition=None) for recipe in seed_book.recipes]

    with pytest.raises(SyncError, match="recipes with nutrition would drop"):
        await sync(
            engine,
            real_catalog,
            blank,
            now=LATER,
            content=seed_book.content,
            documents=documents,
        )

    assert await scalar(engine, kcal) == before > 0
