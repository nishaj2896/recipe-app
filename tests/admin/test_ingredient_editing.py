# ruff: noqa: F811 (the shared fixtures are imported, then used as arguments)
"""Ingredient drafts through the admin (ADR-0028 phase 3b): start, save,
add to a changeset with recipe drafts, check, submit, tick, publish.

Written as `recipe_admin` and published as `recipe_publisher`, on the
database fixtures of tests/admin/test_publisher.py.
"""

import copy
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from recipe_app.admin import checks, edit_routes
from recipe_app.admin.access import AccessVerifier, Person, Role
from recipe_app.admin.app import create_admin_app
from recipe_app.admin.edit_common import EditError
from recipe_app.admin.editing import Editing
from recipe_app.admin.store import AdminStore
from recipe_app.infra import tables
from recipe_app.infra.documents import Documents
from recipe_app.publisher import publish_pending
from tests.admin.test_publisher import (  # noqa: F401 (fixtures)
    OWNER,
    PUBLISHER,
    REVIEWER,
    WRITER,
    AsOwner,
    _recipe,
    _reworded,
    admin_engine,
    database_url,
    documents,
    editing,
    owner,
    publisher,
)
from tests.databases import admin

pytestmark = pytest.mark.anyio

PHOTOS = Person("a" * 32 + ".access", Role.PHOTOS)


def _ingredient(documents: Documents, ingredient_id: str) -> dict[str, Any]:
    found = next(i for i in documents.ingredients if i.id == ingredient_id)
    return copy.deepcopy(dict(found.document))


@pytest.fixture
async def catalog_from_database(database_url: str) -> AsyncIterator[None]:
    await admin(
        database_url, "UPDATE catalog_state SET ingredients_source = 'database'"
    )
    yield
    await admin(database_url, "UPDATE catalog_state SET ingredients_source = 'git'")


@pytest.mark.usefixtures("catalog_from_database")
async def test_an_ingredient_and_a_recipe_go_through_review_and_publish_together(
    editing: Editing,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    document = _ingredient(documents, "cashews")
    document["ingredient"]["allergens"] = []
    recipe, recipe_document = _recipe(documents, "Vegetable Upma")

    changeset = await editing.open_changeset(WRITER, "Cashews are not tree nuts")
    version = await editing.ingredients.start(WRITER, "cashews")
    await editing.ingredients.save(WRITER, "cashews", version, document)
    await editing.ingredients.add(WRITER, changeset, "cashews")
    recipe_version = await editing.start_draft(WRITER, recipe)
    await editing.save_draft(WRITER, recipe, recipe_version, _reworded(recipe_document))
    await editing.add_recipe(WRITER, changeset, recipe)
    detail = await editing.submit(WRITER, changeset)

    report = detail.changeset.report
    assert report is not None
    assert detail.changeset.ingredient_count == 1
    assert [i.status for i in detail.ingredients] == ["in_review"]
    assert report["affected"]
    lines = report["looser_lines"]
    assert lines
    assert all(line.endswith("no longer lists tree-nuts") for line in lines)
    # A writer can't confirm a looser line; a reviewer can.
    with pytest.raises(EditError, match=r"can.t confirm"):
        await editing.tick(WRITER, changeset, lines[0], "")
    # One tick for the group; a line that isn't in the report is refused.
    with pytest.raises(EditError, match="isn't in the current report"):
        await editing.tick(REVIEWER, changeset, [*lines, "x:made up"], "")
    ticked = await editing.tick(REVIEWER, changeset, lines, "")
    assert sorted(t.line for t in ticked.ticks) == sorted(lines)
    again = await editing.tick(REVIEWER, changeset, lines[:1], "")
    assert len(again.ticks) == len(lines)
    await editing.request_publish(PUBLISHER, changeset, "")

    [outcome] = await publish_pending(publisher)

    assert outcome.published, outcome.message
    async with owner.connect() as connection:
        allergens = await connection.scalar(
            select(tables.ingredients.c.allergens).where(
                tables.ingredients.c.id == "cashews"
            )
        )
        status = await connection.scalar(
            select(tables.changesets.c.status).where(
                tables.changesets.c.id == changeset
            )
        )
    assert allergens == []
    assert status == "published"


async def test_publishing_an_ingredient_waits_for_the_catalog_switch_over(
    editing: Editing, documents: Documents
) -> None:
    document = _ingredient(documents, "paneer")
    document["nutrients"][0]["kcal"] = 270
    changeset = await editing.open_changeset(WRITER, "Paneer calories")
    version = await editing.ingredients.start(WRITER, "paneer")
    await editing.ingredients.save(WRITER, "paneer", version, document)
    await editing.ingredients.add(WRITER, changeset, "paneer")
    await editing.submit(WRITER, changeset)

    with pytest.raises(EditError, match="Ingredient publishing is off"):
        await editing.request_publish(PUBLISHER, changeset, "")

    # Withdrawing rejects the version, and a new draft can start.
    await editing.withdraw(WRITER, changeset)
    found = await editing.ingredients.draft_of("paneer")
    assert found is None
    assert await editing.ingredients.start(WRITER, "paneer") == version + 1
    await editing.ingredients.discard(WRITER, "paneer", version + 1)


async def test_an_ingredient_draft_keeps_its_id_and_its_own_entries(
    editing: Editing, documents: Documents
) -> None:
    version = await editing.ingredients.start(WRITER, "spinach")
    try:
        renamed = _ingredient(documents, "spinach")
        renamed["ingredient"]["id"] = "baby-spinach"
        with pytest.raises(EditError, match="can't change the ingredient's id"):
            await editing.ingredients.save(WRITER, "spinach", version, renamed)
        borrowed = _ingredient(documents, "spinach")
        borrowed["nutrients"][0]["id"] = "paneer"
        with pytest.raises(EditError, match="belong to another ingredient"):
            await editing.ingredients.save(WRITER, "spinach", version, borrowed)
        extra = _ingredient(documents, "spinach") | {"recipes": []}
        with pytest.raises(EditError, match="holds only"):
            await editing.ingredients.save(WRITER, "spinach", version, extra)
        with pytest.raises(EditError, match="already has an unpublished"):
            await editing.ingredients.start(WRITER, "spinach")
    finally:
        await editing.ingredients.discard(WRITER, "spinach", version)


async def test_the_photo_token_cant_edit_the_catalog(editing: Editing) -> None:
    with pytest.raises(EditError, match="can't edit ingredients") as refused:
        await editing.ingredients.start(PHOTOS, "paneer")
    assert refused.value.status == 403


async def test_the_editor_previews_what_an_ingredient_change_does(
    admin_engine: AsyncEngine, documents: Documents
) -> None:
    document = _ingredient(documents, "ghee")
    document["ingredient"]["diet"] = "vegan"
    app = create_admin_app(
        AdminStore(admin_engine), AsOwner("t.cloudflareaccess.com", "a" * 64, {}, print)
    )
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://admin",
        headers={
            "Cf-Access-Jwt-Assertion": "checked-elsewhere",
            "Origin": "https://admin.stovekin.app",
        },
    ) as client:
        response = await client.post(
            "/api/ingredients/preview",
            json={"ingredient_id": "ghee", "document": document},
        )
        bad = await client.get("/api/ingredients/Not_A_Slug/draft")

    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["recipes"] > 0
    assert preview["catalog_problems"] == []
    assert any(
        any(line.startswith("now vegan") for line in entry["looser"])
        for entry in preview["affected"]
    )
    assert bad.status_code == 422
    assert OWNER.role is Role.OWNER


class AsPhotos(AccessVerifier):
    def verify(self, token: str) -> Person:
        return PHOTOS


async def test_the_preview_is_for_writers_checks_the_shape_and_is_cached(
    admin_engine: AsyncEngine, documents: Documents, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _ingredient(documents, "ghee")
    document["ingredient"]["diet"] = "vegan"
    headers = {
        "Cf-Access-Jwt-Assertion": "checked-elsewhere",
        "Origin": "https://admin.stovekin.app",
    }
    runs: list[str] = []
    real = checks.ingredient_impact

    def counted(*args: Any) -> dict[str, Any]:
        runs.append(args[0].ingredient_id)
        return real(*args)

    monkeypatch.setattr(edit_routes, "ingredient_impact", counted)
    monkeypatch.setattr(edit_routes, "_PREVIEWS", {})
    owner_app = create_admin_app(
        AdminStore(admin_engine), AsOwner("t.cloudflareaccess.com", "a" * 64, {}, print)
    )
    photos_app = create_admin_app(
        AdminStore(admin_engine),
        AsPhotos("t.cloudflareaccess.com", "a" * 64, {}, print),
    )
    body = {"ingredient_id": "ghee", "document": document}
    async with AsyncClient(
        transport=ASGITransport(app=owner_app), base_url="http://admin", headers=headers
    ) as client:
        first = await client.post("/api/ingredients/preview", json=body)
        again = await client.post("/api/ingredients/preview", json=body)
        foreign = await client.post(
            "/api/ingredients/preview",
            json={
                "ingredient_id": "ghee",
                "document": document | {"weights": [{"id": "salt", "unit": "tsp"}]},
            },
        )
    async with AsyncClient(
        transport=ASGITransport(app=photos_app),
        base_url="http://admin",
        headers=headers,
    ) as client:
        refused = await client.post("/api/ingredients/preview", json=body)

    assert first.status_code == again.status_code == 200, first.text
    assert again.json() == first.json()
    assert runs == ["ghee"]  # the second answer came from the cache
    assert foreign.status_code == 422
    assert refused.status_code == 403


async def test_the_catalog_pages_list_ingredients_and_open_one(
    admin_engine: AsyncEngine, editing: Editing
) -> None:
    version = await editing.ingredients.start(WRITER, "ghee")
    app = create_admin_app(
        AdminStore(admin_engine), AsOwner("t.cloudflareaccess.com", "a" * 64, {}, print)
    )
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://admin",
            headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
        ) as client:
            listed = await client.get("/api/catalog")
            one = await client.get("/api/catalog/ghee")
            missing = await client.get("/api/catalog/no-such-thing")
    finally:
        await editing.ingredients.discard(WRITER, "ghee", version)

    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert len(body["categories"]) > 10
    rows = {row["id"]: row for row in body["ingredients"]}
    assert rows["ghee"]["draft_version"] == version
    assert rows["ghee"]["used_in"] > 0
    assert rows["paneer"]["allergens"] == ["dairy"]
    assert {row["nutrition"] for row in rows.values()} == {"usda", "closest", "none"}
    assert one.status_code == 200, one.text
    item = one.json()
    assert item["document"]["ingredient"]["id"] == "ghee"
    assert item["recipe_names"]
    assert missing.status_code == 404
