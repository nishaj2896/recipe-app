"""The admin's read-only API against a synced database (ADR-0028 phase 2)."""

import copy
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from recipe_app.admin.access import AccessVerifier, Person, Role
from recipe_app.admin.app import create_admin_app
from recipe_app.admin.store import AdminStore
from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.infra.database import create_engine
from recipe_app.infra.documents import Documents, load_documents
from recipe_app.infra.sync import sync
from tests.domain.factories import DATA_DIR

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)


class Everyone(AccessVerifier):
    """Lets every request in as the owner; the real check has its own tests."""

    def verify(self, token: str) -> Person:
        return Person("owner@example.com", Role.OWNER)


@pytest.fixture(scope="module")
def documents() -> Documents:
    return load_documents(DATA_DIR)


@pytest.fixture
async def engine(migrated_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(migrated_database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def client(
    engine: AsyncEngine,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> AsyncIterator[AsyncClient]:
    await sync(
        engine,
        real_catalog,
        seed_book.recipes,
        now=NOW,
        content=seed_book.content,
        documents=documents,
    )
    app = create_admin_app(
        AdminStore(engine), Everyone("t.cloudflareaccess.com", "a" * 64, {}, print)
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        yield client


async def json(client: AsyncClient, path: str, **params: Any) -> Any:
    response = await client.get(path, params=params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


async def test_me_and_totals(client: AsyncClient, documents: Documents) -> None:
    assert await json(client, "/api/me") == {
        "email": "owner@example.com",
        "role": "owner",
        "can_edit": False,
    }
    totals = await json(client, "/api/totals")
    assert totals["recipes"] == len(documents.recipes)
    assert totals["ingredients"] == len(documents.ingredients)
    assert totals["drafts"] == 0
    assert totals["last_actor"] == "git import"
    assert totals["read_only"] is True


async def test_search_needs_every_word(client: AsyncClient) -> None:
    page = await json(client, "/api/recipes", q="carrot poriyal")
    names = [r["name"] for r in page["recipes"]]
    assert "Carrot Poriyal" in names
    assert page["total"] == len(names)
    first = next(r for r in page["recipes"] if r["name"] == "Carrot Poriyal")
    assert first["version"] == 1
    assert "Sambar" in first["pairs_with"]

    nothing = await json(client, "/api/recipes", q="100%_\\")
    assert nothing == {"total": 0, "recipes": []}
    assert (await json(client, "/api/recipes", q="carrot zzz"))["total"] == 0


async def test_search_matches_each_other_name_on_its_own(client: AsyncClient) -> None:
    found = await json(client, "/api/recipes", q="mac n cheese")
    assert found["total"] >= 1
    # JSON punctuation between two names must not match.
    across = await json(client, "/api/recipes", q='cheese", "mac')
    assert across == {"total": 0, "recipes": []}


async def test_pages_are_ordered_and_capped(
    client: AsyncClient, documents: Documents
) -> None:
    first = await json(client, "/api/recipes", limit=100)
    second = await json(client, "/api/recipes", limit=100, offset=100)
    assert first["total"] == len(documents.recipes)
    names = [r["name"] for r in first["recipes"] + second["recipes"]]
    assert len(names) == 200
    assert len(set(names)) == 200  # no recipe on both pages
    assert (await client.get("/api/recipes", params={"limit": 101})).status_code == 422


async def test_a_recipe_shows_its_document_answers_and_history(
    client: AsyncClient, documents: Documents
) -> None:
    item = next(r for r in documents.recipes if r.document["name"] == "Carrot Poriyal")
    shown = await json(client, f"/api/recipes/{item.id}")
    assert shown["document"] == item.document
    assert shown["version"] == shown["published_version"] == 1
    assert shown["file"] == item.file
    assert shown["answers"]["diet"] == "vegan"
    assert shown["ingredient_names"]["carrot"] == "Carrot"
    assert [v["version"] for v in shown["versions"]] == [1]
    missing = await client.get("/api/recipes/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404


async def test_compare_shows_changes_and_their_food_safety(
    engine: AsyncEngine,
    client: AsyncClient,
    real_catalog: IngredientCatalog,
    seed_book: RecipeBook,
    documents: Documents,
) -> None:
    item = next(r for r in documents.recipes if r.document["name"] == "Carrot Poriyal")
    edited = copy.deepcopy(dict(item.document))
    edited["cook_minutes"] = 8
    edited["steps"][0] = "Peel and finely grate the carrots."
    edited["ingredients"].append({"id": "ghee", "amount": 1, "unit": "tsp"})
    changed = replace(
        documents,
        recipes=[
            replace(r, document=edited) if r is item else r for r in documents.recipes
        ],
    )
    await sync(
        engine,
        real_catalog,
        seed_book.recipes,
        now=NOW + timedelta(hours=1),
        content=seed_book.content,
        documents=changed,
    )

    result = await json(
        client, f"/api/recipes/{item.id}/compare", **{"from": 1, "to": 2}
    )
    fields = [c["field"] for c in result["changes"]]
    assert fields[:2] == ["cook_minutes", "ingredients[10]"]
    assert "steps[0]" in fields
    # Ghee is dairy: a stricter change, never a looser one.
    assert result["safety"]["looser"] == []
    assert any("dairy" in line for line in result["safety"]["stricter"])

    shown = await json(client, f"/api/recipes/{item.id}")
    assert [(v["version"], v["status"]) for v in shown["versions"]] == [
        (2, "published"),
        (1, "superseded"),
    ]
    old = await json(client, f"/api/recipes/{item.id}", version=1)
    assert old["document"] == item.document
