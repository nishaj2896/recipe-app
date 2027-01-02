# ruff: noqa: F811 (the shared fixtures are imported, then used as arguments)
"""Ingredient changesets: the stricter check and the publish (ADR-0028 phase 3b).

The check is plain Python over the real data files. The publish runs through
the production logins, like tests/admin/test_publisher.py, whose database
fixtures it shares: ingredient drafts are written as `recipe_admin` (so these
tests prove its grants and triggers too) and published as `recipe_publisher`.
"""

import copy
import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from recipe_app.admin.checks import (
    IngredientDraft,
    book_with,
    catalog_of,
    check_changeset,
    reached_recipes,
)
from recipe_app.domain.nutrition import with_nutrition
from recipe_app.infra import tables
from recipe_app.infra.authoring import read_published
from recipe_app.infra.database import READ_WRITE
from recipe_app.infra.documents import Documents, digest
from recipe_app.publisher import (
    changeset_drafts,
    changeset_ingredient_drafts,
    fingerprint,
    publish_pending,
    publish_request,
)
from tests.admin.test_publisher import (  # noqa: F401 (fixtures)
    PUBLISHER,
    REVIEWER,
    WRITER,
    admin_engine,
    database_url,
    documents,
    owner,
    publisher,
)
from tests.databases import admin

pytestmark = pytest.mark.anyio


def _ingredient(documents: Documents, ingredient_id: str) -> dict[str, Any]:
    found = next(i for i in documents.ingredients if i.id == ingredient_id)
    return copy.deepcopy(dict(found.document))


def _draft(
    documents: Documents, ingredient_id: str, document: dict[str, Any]
) -> IngredientDraft:
    base = _ingredient(documents, ingredient_id)
    return IngredientDraft(
        ingredient_id=ingredient_id,
        version=2,
        sha256=digest(document),
        document=document,
        based_on_sha256=digest(base),
        based_on_document=base,
    )


def _check(documents: Documents, *drafts: IngredientDraft) -> Any:
    catalog, nutrition = catalog_of(documents)
    return check_changeset(
        [], documents, catalog, nutrition, catalog.content_hash, drafts
    )


def _users(documents: Documents, ingredient_id: str) -> set[str]:
    return {
        r.id
        for r in documents.recipes
        if any(item["id"] == ingredient_id for item in r.document["ingredients"])
    }


# --- The check --------------------------------------------------------------


def test_words_two_ingredients_already_share_dont_block_an_edit(
    documents: Documents,
) -> None:
    # Basil and dried basil both answer to "basil" today.
    document = _ingredient(documents, "dried-basil")
    document["ingredient"]["search_terms"] = [
        *document["ingredient"].get("search_terms", []),
        "sukha tulsi",
    ]
    checked = _check(documents, _draft(documents, "dried-basil", document))
    [ingredient] = checked.report["ingredients"]
    assert ingredient["clashes"] == []


def test_a_looser_ingredient_flag_lists_every_recipe_it_reaches(
    documents: Documents,
) -> None:
    document = _ingredient(documents, "cashews")
    document["ingredient"]["allergens"] = []

    checked = _check(documents, _draft(documents, "cashews", document))

    report = checked.report
    assert checked.passed, report
    reached = {entry["id"] for entry in report["affected"]}
    # Every recipe with cashews, unless another line still lists tree nuts.
    assert reached
    assert reached <= _users(documents, "cashews")
    for entry in report["affected"]:
        assert entry["ingredients"] == ["cashews"]
        assert "no longer lists tree-nuts" in entry["looser"]
    assert report["looser_lines"] == sorted(
        f"{entry['id']}:no longer lists tree-nuts" for entry in report["affected"]
    )
    [ingredient] = report["ingredients"]
    assert (ingredient["id"], ingredient["recipes"]) == ("cashews", len(reached))


def test_a_stricter_flag_and_a_nutrition_change_need_no_tick(
    documents: Documents,
) -> None:
    document = _ingredient(documents, "paneer")
    document["ingredient"]["allergens"] = ["dairy", "soy"]
    document["nutrients"][0]["kcal"] = 265

    checked = _check(documents, _draft(documents, "paneer", document))

    report = checked.report
    assert checked.passed, report
    assert report["looser_lines"] == []
    assert {entry["id"] for entry in report["affected"]} == _users(documents, "paneer")
    some = report["affected"][0]
    assert "now lists soy" in some["stricter"]
    before, after = some["nutrition"]["kcal"]
    assert after < before


def test_the_check_refuses_a_new_search_term_clash_and_a_retired_one_in_use(
    documents: Documents,
) -> None:
    clash = _ingredient(documents, "paneer")
    clash["ingredient"]["search_terms"].append("Methi")
    checked = _check(documents, _draft(documents, "paneer", clash))
    # A term finds one ingredient: a new clash fails the check.
    assert not checked.passed
    [ingredient] = checked.report["ingredients"]
    assert ingredient["clashes"] == ["'methi' also finds Fenugreek leaves"]

    retired = _ingredient(documents, "paneer")
    retired["ingredient"]["retired"] = True
    checked = _check(documents, _draft(documents, "paneer", retired))
    assert not checked.passed
    assert any(
        "still uses retired ingredient 'paneer'" in problem
        for problem in checked.report["book_problems"]
    )


def test_an_ingredient_report_is_about_the_ingredient_versions_too(
    documents: Documents,
) -> None:
    first = _ingredient(documents, "paneer")
    first["nutrients"][0]["kcal"] = 280
    second = copy.deepcopy(first)
    second["nutrients"][0]["kcal"] = 281

    one = _check(documents, _draft(documents, "paneer", first))
    two = _check(documents, _draft(documents, "paneer", second))

    assert one.checked_hash != two.checked_hash
    assert one.looser_digest != two.looser_digest


# --- The publish ------------------------------------------------------------


@pytest.fixture
async def catalog_from_database(database_url: str) -> AsyncIterator[None]:
    # The catalog flip, for these tests only.
    await admin(
        database_url, "UPDATE catalog_state SET ingredients_source = 'database'"
    )
    yield
    await admin(database_url, "UPDATE catalog_state SET ingredients_source = 'git'")


async def _write(engine: AsyncEngine) -> Any:
    return engine.execution_options(**{READ_WRITE: True}).begin()


async def _execute(engine: AsyncEngine, statement: Any) -> None:
    async with await _write(engine) as connection:
        await connection.execute(statement)


async def _submitted_ingredient(
    admin_engine: AsyncEngine,
    ingredient_id: str,
    document: dict[str, Any],
    author: str = WRITER.email,
) -> tuple[UUID, list[str]]:
    """What the admin's submit does, written as `recipe_admin`: a draft, a
    changeset holding it, the checks' report, then both frozen for review."""
    now = datetime.now(UTC)
    async with await _write(admin_engine) as connection:
        head = (
            await connection.execute(
                select(tables.ingredient_heads.c.published_version).where(
                    tables.ingredient_heads.c.id == ingredient_id
                )
            )
        ).scalar_one()
        latest = (
            await connection.execute(
                select(tables.ingredient_versions.c.version)
                .where(tables.ingredient_versions.c.ingredient_id == ingredient_id)
                .order_by(tables.ingredient_versions.c.version.desc())
                .limit(1)
            )
        ).scalar_one()
        version = latest + 1
        await connection.execute(
            insert(tables.ingredient_versions).values(
                ingredient_id=ingredient_id,
                version=version,
                document=document,
                schema_version=1,
                sha256=digest(document),
                status="draft",
                based_on=head,
                author=author,
                created_at=now,
            )
        )
        changeset = (
            await connection.execute(
                insert(tables.changesets)
                .values(
                    title=f"Edit {ingredient_id}",
                    status="open",
                    author=author,
                    created_at=now,
                    updated_at=now,
                )
                .returning(tables.changesets.c.id)
            )
        ).scalar_one()
        await connection.execute(
            insert(tables.changeset_ingredient_versions).values(
                changeset_id=changeset, ingredient_id=ingredient_id, version=version
            )
        )
        published = await read_published(connection)
        drafts = await changeset_ingredient_drafts(connection, changeset)
        catalog, nutrition = catalog_of(published)
        checked = check_changeset(
            [], published, catalog, nutrition, catalog.content_hash, drafts
        )
        assert checked.passed, checked.report
        await connection.execute(
            update(tables.ingredient_versions)
            .where(
                tables.ingredient_versions.c.ingredient_id == ingredient_id,
                tables.ingredient_versions.c.version == version,
            )
            .values(status="in_review")
        )
        await connection.execute(
            update(tables.changesets)
            .where(tables.changesets.c.id == changeset)
            .values(
                status="submitted",
                submitted_at=now,
                report=checked.report,
                checked_at=now,
                checked_hash=checked.checked_hash,
                looser_digest=checked.looser_digest,
            )
        )
    return changeset, list(checked.report["looser_lines"])


async def _tick(admin_engine: AsyncEngine, changeset: UUID, line: str) -> None:
    async with await _write(admin_engine) as connection:
        digest_ = (
            await connection.execute(
                select(tables.changesets.c.looser_digest).where(
                    tables.changesets.c.id == changeset
                )
            )
        ).scalar_one()
        await connection.execute(
            insert(tables.changeset_ticks).values(
                changeset_id=changeset,
                line=line,
                looser_digest=digest_,
                actor=REVIEWER.email,
                at=datetime.now(UTC),
                reason="",
            )
        )


async def _request(admin_engine: AsyncEngine, changeset: UUID) -> UUID:
    async with await _write(admin_engine) as connection:
        request: UUID = (
            await connection.execute(
                insert(tables.publish_requests)
                .values(
                    changeset_id=changeset,
                    requested_by=PUBLISHER.email,
                    requested_at=datetime.now(UTC),
                )
                .returning(tables.publish_requests.c.id)
            )
        ).scalar_one()
    return request


async def _scalars(connection: AsyncConnection, statement: Any) -> list[Any]:
    return list((await connection.scalars(statement)).all())


@pytest.mark.usefixtures("catalog_from_database")
async def test_an_ingredient_publish_rewrites_every_recipe_that_uses_it(
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
) -> None:
    async with owner.connect() as connection:
        before = await read_published(connection)
        hash_before = await connection.scalar(
            select(tables.catalog_state.c.content_hash)
        )
    document = _ingredient(before, "paneer")
    document["ingredient"]["search_terms"].append("paneer block")
    document["nutrients"][0]["kcal"] = 265
    users = _users(before, "paneer")
    changeset, lines = await _submitted_ingredient(admin_engine, "paneer", document)
    assert lines == []
    await _request(admin_engine, changeset)

    [outcome] = await publish_pending(publisher)

    assert outcome.published, outcome.message
    async with owner.connect() as connection:
        after = await read_published(connection)
        terms = await _scalars(
            connection,
            select(tables.ingredient_search_terms.c.term)
            .where(tables.ingredient_search_terms.c.ingredient_id == "paneer")
            .order_by(tables.ingredient_search_terms.c.position),
        )
        kcal = dict(
            (
                await connection.execute(
                    select(tables.recipes.c.id, tables.recipes.c.kcal).where(
                        tables.recipes.c.id.in_([UUID(u) for u in users])
                    )
                )
            ).all()
        )
        state = (await connection.execute(select(tables.catalog_state))).one()
        log = (
            await connection.execute(
                select(tables.publish_log).where(
                    tables.publish_log.c.counter == outcome.counter
                )
            )
        ).one()
        versions = (
            await connection.execute(
                select(
                    tables.ingredient_versions.c.version,
                    tables.ingredient_versions.c.status,
                )
                .where(tables.ingredient_versions.c.ingredient_id == "paneer")
                .order_by(tables.ingredient_versions.c.version)
            )
        ).all()
        audit = await _scalars(
            connection,
            select(tables.audit_log.c.entity).where(
                tables.audit_log.c.action == "publish",
                tables.audit_log.c.detail["publish"].astext == str(outcome.counter),
            ),
        )

    # The catalog row and its hash.
    assert terms == [
        *_ingredient(before, "paneer")["ingredient"]["search_terms"],
        "paneer block",
    ]
    catalog, nutrition = catalog_of(after)
    assert state.content_hash == catalog.content_hash != hash_before
    assert log.content_hash == state.content_hash
    assert log.ingredient_ids == ["paneer"]
    # Every recipe with paneer, and only those, computed with the new catalog.
    assert {str(r) for r in log.recipe_ids} == users
    book = with_nutrition(book_with((), after, catalog), nutrition)
    for recipe in book.recipes:
        if str(recipe.id) in users:
            assert recipe.nutrition is not None
            assert kcal[recipe.id] == recipe.nutrition.kcal
    assert [tuple(v) for v in versions][-2:] == [
        (versions[-2].version, "superseded"),
        (versions[-1].version, "published"),
    ]
    assert sorted(audit) == ["changeset", "ingredient"]
    assert next(i for i in after.ingredients if i.id == "paneer").document == document


@pytest.mark.usefixtures("catalog_from_database")
async def test_a_looser_ingredient_change_needs_every_line_ticked(
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
) -> None:
    async with owner.connect() as connection:
        before = await read_published(connection)
    document = _ingredient(before, "cashews")
    document["ingredient"]["allergens"] = []
    changeset, lines = await _submitted_ingredient(admin_engine, "cashews", document)
    assert lines
    for line in lines[:-1]:
        await _tick(admin_engine, changeset, line)
    await _request(admin_engine, changeset)

    [refused] = await publish_pending(publisher)

    assert not refused.published
    assert "1 looser line(s) are not confirmed" in refused.message
    await _tick(admin_engine, changeset, lines[-1])
    await _request(admin_engine, changeset)
    [published] = await publish_pending(publisher)
    assert published.published, published.message
    async with owner.connect() as connection:
        allergens = (
            await connection.execute(
                select(tables.ingredients.c.allergens).where(
                    tables.ingredients.c.id == "cashews"
                )
            )
        ).scalar_one()
    assert allergens == []


async def test_ingredient_publishing_is_off_until_the_catalog_flip(
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
) -> None:
    async with owner.connect() as connection:
        before = await read_published(connection)
    document = _ingredient(before, "fenugreek-leaves")
    document["ingredient"]["search_terms"].append("kasuri methi leaves fresh")
    changeset, _ = await _submitted_ingredient(
        admin_engine, "fenugreek-leaves", document
    )
    await _request(admin_engine, changeset)

    [outcome] = await publish_pending(publisher)

    assert not outcome.published
    assert "catalog still comes from Git" in outcome.message


@pytest.mark.usefixtures("catalog_from_database")
async def test_the_function_rewrites_every_recipe_or_none(
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
) -> None:
    async with owner.connect() as connection:
        before = await read_published(connection)
    document = _ingredient(before, "spinach")
    document["nutrients"][0]["kcal"] += 1
    changeset, _ = await _submitted_ingredient(admin_engine, "spinach", document)
    request = await _request(admin_engine, changeset)
    async with publisher.begin() as connection:
        await connection.execute(
            update(tables.publish_requests)
            .where(tables.publish_requests.c.id == request)
            .values(status="running", started_at=datetime.now(UTC))
        )
        digest_ = (
            await connection.execute(
                select(tables.changesets.c.looser_digest).where(
                    tables.changesets.c.id == changeset
                )
            )
        ).scalar_one()
        drafts = await changeset_drafts(connection, changeset)
        ingredient_drafts = await changeset_ingredient_drafts(connection, changeset)
    print_ = fingerprint(drafts, ingredient_drafts)
    catalog, _ = catalog_of(before)
    users = sorted(
        r.id for r in reached_recipes(book_with((), before, catalog), {"spinach"})
    )
    assert len(users) > 1

    async def call(rows: dict[str, Any]) -> None:
        async with publisher.begin() as connection:
            await connection.execute(
                text("SELECT publish_changeset(:r, :f, :d, CAST(:rows AS jsonb))"),
                {"r": request, "f": print_, "d": digest_, "rows": json.dumps(rows)},
            )

    ingredient = {"id": "spinach"}
    good_hash = hashlib.sha256(b"x").hexdigest()
    # One recipe short.
    with pytest.raises(DBAPIError, match="not the recipes of changeset"):
        await call(
            {
                "recipes": [{"id": str(u)} for u in users[1:]],
                "ingredients": [ingredient],
                "content_hash": good_hash,
            }
        )
    # No new catalog hash.
    with pytest.raises(DBAPIError, match="needs the new catalog hash"):
        await call(
            {"recipes": [{"id": str(u)} for u in users], "ingredients": [ingredient]}
        )
    # Another ingredient's row.
    with pytest.raises(DBAPIError, match="not the ingredients of changeset"):
        await call(
            {
                "recipes": [{"id": str(u)} for u in users],
                "ingredients": [{"id": "paneer"}],
                "content_hash": good_hash,
            }
        )
    # The real call still works afterwards: nothing above changed anything.
    outcome = await publish_request(publisher, request)
    assert outcome.published, outcome.message


async def test_the_admin_writes_ingredient_drafts_only_on_the_recipe_terms(
    admin_engine: AsyncEngine,
    owner: AsyncEngine,
) -> None:
    async with owner.connect() as connection:
        before = await read_published(connection)
        head = (
            await connection.execute(
                select(tables.ingredient_heads).where(
                    tables.ingredient_heads.c.id == "cumin-seeds"
                )
            )
        ).one()
    document = _ingredient(before, "cumin-seeds")
    row = {
        "ingredient_id": "cumin-seeds",
        "document": document,
        "schema_version": 1,
        "sha256": digest(document),
        "author": WRITER.email,
        "created_at": datetime.now(UTC),
    }
    for values, message in (
        (
            {"version": 99, "status": "draft", "based_on": head.published_version},
            "next version of its ingredient",
        ),
        (
            {"version": head.published_version + 1, "status": "draft", "based_on": 0},
            "based on the published version",
        ),
        (
            {
                "version": head.published_version + 1,
                "status": "published",
                "based_on": head.published_version,
                "published_at": datetime.now(UTC),
            },
            "may only create drafts",
        ),
    ):
        with pytest.raises(DBAPIError, match=message):
            await _execute(
                admin_engine, insert(tables.ingredient_versions).values(**row, **values)
            )
    # A published version can't join a changeset.
    async with await _write(admin_engine) as connection:
        changeset = (
            await connection.execute(
                insert(tables.changesets)
                .values(
                    title="Not a draft",
                    status="open",
                    author=WRITER.email,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
                .returning(tables.changesets.c.id)
            )
        ).scalar_one()
    joins = insert(tables.changeset_ingredient_versions).values(
        changeset_id=changeset,
        ingredient_id="cumin-seeds",
        version=head.published_version,
    )
    with pytest.raises(DBAPIError, match="only a draft can join"):
        await _execute(admin_engine, joins)
    # A real draft can be written and discarded.
    async with await _write(admin_engine) as connection:
        await connection.execute(
            insert(tables.ingredient_versions).values(
                **row,
                version=head.published_version + 1,
                status="draft",
                based_on=head.published_version,
            )
        )
        await connection.execute(
            delete(tables.ingredient_versions).where(
                tables.ingredient_versions.c.ingredient_id == "cumin-seeds",
                tables.ingredient_versions.c.status == "draft",
            )
        )
