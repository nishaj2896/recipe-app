"""Drafts, changesets and ticks, written as the admin's own login
(ADR-0028 phase 2, part 2).

The engine connects as `recipe_admin` with the read-only default it has in
production, so these tests also prove the grants and the read-write
transactions are enough, and that the database's own rules hold.
"""

import asyncio
import copy
import re
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from recipe_app.admin.access import AccessVerifier, Person, Role
from recipe_app.admin.app import create_admin_app
from recipe_app.admin.edit_common import EditError
from recipe_app.admin.editing import Editing
from recipe_app.admin.store import AdminStore
from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.infra import tables
from recipe_app.infra.database import EngineLimits, create_engine
from recipe_app.infra.documents import Documents, load_documents
from recipe_app.infra.sync import sync
from tests.databases import (
    admin,
    create_database,
    database_server,
    drop_database,
    migrate,
)
from tests.domain.factories import DATA_DIR

pytestmark = pytest.mark.anyio

WRITER = Person("writer@example.com", Role.WRITER)
REVIEWER = Person("reviewer@example.com", Role.REVIEWER)
OWNER = Person("owner@example.com", Role.OWNER)
READER = Person("reader@example.com", Role.READER)
SECOND_REVIEWER = Person("second@example.com", Role.REVIEWER)
SECOND_WRITER = Person("writer2@example.com", Role.WRITER)

ROLE = """
DO $$
BEGIN
    CREATE ROLE recipe_admin NOLOGIN;
EXCEPTION WHEN duplicate_object THEN NULL;
END
$$
"""
# As the database owner grants it (ADR-0028 rule 5).
READS = (
    "GRANT SELECT ON recipe_heads, recipe_versions, ingredient_heads, "
    "ingredient_versions, audit_log, publish_log, categories TO recipe_admin"
)


@pytest.fixture(scope="module")
def documents() -> Documents:
    return load_documents(DATA_DIR)


@pytest.fixture(scope="module")
def database_url(
    real_catalog: IngredientCatalog, seed_book: RecipeBook, documents: Documents
) -> Iterator[str]:
    server = database_server()
    url = create_database(server)
    try:
        asyncio.run(admin(url, ROLE))
        migrate(url)
        asyncio.run(admin(url, READS))

        async def seed() -> None:
            engine = create_async_engine(url)
            try:
                await sync(
                    engine,
                    real_catalog,
                    seed_book.recipes,
                    now=datetime.now(UTC),
                    content=seed_book.content,
                    documents=documents,
                )
            finally:
                await engine.dispose()

        asyncio.run(seed())
        yield url
    finally:
        drop_database(server, url)


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    """The admin's own engine (with its begin hook) connected as
    recipe_admin, read only by default, as in production."""
    engine = create_engine(
        database_url,
        EngineLimits(statement_timeout=30, pool_timeout=5, connect_timeout=5),
        server_settings={"role": "recipe_admin", "default_transaction_read_only": "on"},
    )

    yield engine
    await engine.dispose()


@pytest.fixture
def editing(engine: AsyncEngine) -> Editing:
    return Editing(AdminStore(engine))


def recipe_id(documents: Documents, name: str) -> UUID:
    return UUID(next(r.id for r in documents.recipes if r.document["name"] == name))


def published(documents: Documents, name: str) -> dict[str, Any]:
    found = next(r for r in documents.recipes if r.document["name"] == name)
    return copy.deepcopy(dict(found.document))


def coconut_oil(document: dict[str, Any]) -> dict[str, Any]:
    for item in document["ingredients"]:
        if item["id"] == "ghee":
            item["id"] = "coconut-oil"
    document["steps"] = [s.replace("ghee", "coconut oil") for s in document["steps"]]
    return document


async def drafted(
    editing: Editing, documents: Documents, name: str, document: dict[str, Any]
) -> tuple[UUID, int]:
    recipe = recipe_id(documents, name)
    version = await editing.start_draft(WRITER, recipe)
    await editing.save_draft(WRITER, recipe, version, document)
    return recipe, version


async def test_a_looser_edit_goes_from_draft_to_review_with_a_tick(
    editing: Editing, documents: Documents
) -> None:
    recipe, version = await drafted(
        editing,
        documents,
        "Vegetable Upma",
        coconut_oil(published(documents, "Vegetable Upma")),
    )
    assert version == 2
    changeset = await editing.open_changeset(WRITER, "  Vegan   upma ")
    await editing.add_recipe(WRITER, changeset, recipe)

    detail = await editing.submit(WRITER, changeset)

    assert detail.changeset.title == "Vegan upma"
    assert detail.changeset.status == "submitted"
    assert detail.report_current
    assert [d.status for d in detail.drafts] == ["in_review"]
    lines = detail.changeset.report["looser_lines"]  # type: ignore[index]
    assert lines == [
        f"{recipe}:no longer lists dairy",
        f"{recipe}:now vegan (was vegetarian)",
    ]

    # Frozen for review: the draft can't be edited any more.
    with pytest.raises(EditError, match="in review and can't be edited"):
        await editing.save_draft(
            WRITER, recipe, version, published(documents, "Vegetable Upma")
        )

    detail = await editing.tick(REVIEWER, changeset, lines[0], "")
    assert [(t.line, t.actor) for t in detail.ticks] == [(lines[0], REVIEWER.email)]


async def test_no_one_confirms_their_own_change_but_the_owner_with_a_reason(
    editing: Editing, documents: Documents
) -> None:
    name = "Broken Wheat Upma"
    recipe = recipe_id(documents, name)
    version = await editing.start_draft(OWNER, recipe)
    await editing.save_draft(
        OWNER, recipe, version, coconut_oil(published(documents, name))
    )
    changeset = await editing.open_changeset(OWNER, "Vegan broken wheat upma")
    await editing.add_recipe(OWNER, changeset, recipe)
    detail = await editing.submit(OWNER, changeset)
    line = detail.changeset.report["looser_lines"][0]  # type: ignore[index]

    with pytest.raises(EditError, match="can't confirm"):
        await editing.tick(WRITER, changeset, line, "looks right")
    with pytest.raises(EditError, match="say why"):
        await editing.tick(OWNER, changeset, line, "  ")
    with pytest.raises(EditError, match="isn't in the current report"):
        await editing.tick(REVIEWER, changeset, "made-up line", "")

    detail = await editing.tick(OWNER, changeset, line, "standard with coconut oil")
    assert [t.reason for t in detail.ticks] == ["standard with coconut oil"]


async def test_a_reviewer_who_wrote_the_change_cannot_confirm_it(
    editing: Editing, documents: Documents
) -> None:
    name = "Semiya Upma"
    recipe = recipe_id(documents, name)
    version = await editing.start_draft(REVIEWER, recipe)
    document = published(documents, name)
    for item in document["ingredients"]:
        if item["id"] == "oil":
            item["id"] = "ghee"
    document["steps"] = [re.sub(r"\boil\b", "ghee", s) for s in document["steps"]]
    await editing.save_draft(REVIEWER, recipe, version, document)
    changeset = await editing.open_changeset(REVIEWER, "Ghee semiya upma")
    await editing.add_recipe(REVIEWER, changeset, recipe)
    detail = await editing.submit(REVIEWER, changeset)
    # Ghee adds dairy: stricter, nothing to confirm.
    assert detail.changeset.report["looser_lines"] == []  # type: ignore[index]


async def test_saving_into_someone_elses_draft_makes_it_your_work_too(
    editing: Editing, documents: Documents
) -> None:
    """Four eyes (ADR-0028 D4): a reviewer who saved the looser edit into a
    draft someone else started can't be the one to confirm it."""
    name = "Soya Upma"
    recipe = recipe_id(documents, name)
    version = await editing.start_draft(WRITER, recipe)
    await editing.save_draft(
        REVIEWER, recipe, version, coconut_oil(published(documents, name))
    )
    changeset = await editing.open_changeset(WRITER, "Vegan soya upma")
    await editing.add_recipe(WRITER, changeset, recipe)
    detail = await editing.submit(WRITER, changeset)
    line = f"{recipe}:no longer lists dairy"
    assert line in detail.changeset.report["looser_lines"]  # type: ignore[index]

    with pytest.raises(EditError, match="Someone else must confirm"):
        await editing.tick(REVIEWER, changeset, line, "")
    detail = await editing.tick(SECOND_REVIEWER, changeset, line, "")
    assert [t.actor for t in detail.ticks] == [SECOND_REVIEWER.email]


async def test_only_the_opener_or_a_reviewer_withdraws_a_changeset(
    editing: Editing, documents: Documents
) -> None:
    recipe = recipe_id(documents, "Ven Pongal")
    await editing.start_draft(WRITER, recipe)
    changeset = await editing.open_changeset(WRITER, "Pongal")
    await editing.add_recipe(WRITER, changeset, recipe)
    with pytest.raises(EditError, match="Only whoever opened"):
        await editing.withdraw(SECOND_WRITER, changeset)
    await editing.withdraw(REVIEWER, changeset)


async def test_two_drafts_started_at_once_leave_one_and_a_clear_refusal(
    editing: Editing, documents: Documents
) -> None:
    recipe = recipe_id(documents, "Tamarind Rice")
    results = await asyncio.gather(
        editing.start_draft(WRITER, recipe),
        editing.start_draft(SECOND_WRITER, recipe),
        return_exceptions=True,
    )
    refused = [r for r in results if isinstance(r, BaseException)]
    assert len(refused) == 1
    assert isinstance(refused[0], EditError)
    assert refused[0].status == 409


async def test_a_failed_check_keeps_the_report_and_the_changeset_open(
    editing: Editing, documents: Documents
) -> None:
    name = "Carrot Poriyal"
    document = published(documents, name)
    document["ingredients"].append({"id": "lemon", "amount": 0.5, "unit": "medium"})
    recipe, _ = await drafted(editing, documents, name, document)
    changeset = await editing.open_changeset(WRITER, "Lemon poriyal")
    await editing.add_recipe(WRITER, changeset, recipe)

    with pytest.raises(EditError, match="found problems"):
        await editing.submit(WRITER, changeset)

    detail = await editing.detail(changeset)
    assert detail.changeset.status == "open"
    assert detail.report_current
    [entry] = detail.changeset.report["recipes"]  # type: ignore[index]
    assert entry["problems"][0]["rule"] == "unused"
    assert [d.status for d in detail.drafts] == ["draft"]


async def test_an_edit_after_a_check_makes_the_report_stale(
    editing: Editing, documents: Documents
) -> None:
    name = "Beetroot Poriyal"
    document = published(documents, name)
    recipe, version = await drafted(editing, documents, name, document)
    changeset = await editing.open_changeset(WRITER, "Beetroot")
    await editing.add_recipe(WRITER, changeset, recipe)
    assert (await editing.check(WRITER, changeset)).report_current

    document["serves"] = 3
    await editing.save_draft(WRITER, recipe, version, document)

    assert not (await editing.detail(changeset)).report_current


async def test_one_unpublished_edit_per_recipe(
    editing: Editing, documents: Documents
) -> None:
    recipe = recipe_id(documents, "Lemon Rice")
    await editing.start_draft(WRITER, recipe)
    with pytest.raises(EditError, match="already has an unpublished v2"):
        await editing.start_draft(WRITER, recipe)


async def test_withdrawing_keeps_open_drafts_and_rejects_reviewed_ones(
    editing: Editing, documents: Documents
) -> None:
    kept = recipe_id(documents, "Tomato Rice")
    kept_version = await editing.start_draft(WRITER, kept)
    first = await editing.open_changeset(WRITER, "Open one")
    await editing.add_recipe(WRITER, first, kept)
    await editing.withdraw(WRITER, first)
    draft = await editing.draft_of(kept)
    assert draft is not None
    assert (draft.version, draft.status, draft.changeset_id) == (
        kept_version,
        "draft",
        None,
    )

    name = "Coconut Rice"
    recipe, version = await drafted(
        editing, documents, name, published(documents, name)
    )
    second = await editing.open_changeset(WRITER, "Submitted one")
    await editing.add_recipe(WRITER, second, recipe)
    await editing.submit(WRITER, second)
    await editing.withdraw(WRITER, second)

    assert await editing.draft_of(recipe) is None
    with pytest.raises(EditError, match="withdrawn"):
        await editing.add_recipe(WRITER, second, recipe)
    # The work can start again as the next version.
    assert await editing.start_draft(WRITER, recipe) == version + 1


async def test_a_draft_keeps_its_id_and_a_reader_cannot_write(
    editing: Editing, documents: Documents
) -> None:
    name = "Jeera Rice"
    recipe = recipe_id(documents, name)
    with pytest.raises(EditError, match="can't edit recipes"):
        await editing.start_draft(READER, recipe)
    version = await editing.start_draft(WRITER, recipe)
    moved = published(documents, name) | {"id": "01a188e6-0000-7000-8000-000000000000"}
    with pytest.raises(EditError, match="can't change the recipe's id"):
        await editing.save_draft(WRITER, recipe, version, moved)


async def test_every_write_leaves_an_audit_row(
    editing: Editing, engine: AsyncEngine, documents: Documents
) -> None:
    name = "Curd Rice"
    document = published(documents, name)
    document["serves"] = 3
    recipe, version = await drafted(editing, documents, name, document)
    await editing.discard_draft(WRITER, recipe, version)

    log = tables.audit_log
    async with engine.connect() as connection:
        rows = (
            await connection.execute(
                select(log.c.action, log.c.actor, log.c.version)
                .where(log.c.entity_id == str(recipe), log.c.action != "import")
                .order_by(log.c.id)
            )
        ).all()
        read_only = await connection.scalar(text("SHOW transaction_read_only"))
    assert [tuple(r) for r in rows] == [
        ("start draft", WRITER.email, version),
        ("save draft", WRITER.email, version),
        ("discard draft", WRITER.email, version),
    ]
    assert read_only == "on"


# --------------------------------------------------------------------------
# The HTTP routes, through the whole app.

ORIGIN = "https://admin.stovekin.app"


class AsWriter(AccessVerifier):
    def verify(self, token: str) -> Person:
        return WRITER


@pytest.fixture
async def client(engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    verifier = AsWriter("t.cloudflareaccess.com", "a" * 64, {}, print)
    app = create_admin_app(AdminStore(engine), verifier)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere", "Origin": ORIGIN},
    ) as client:
        yield client


async def test_the_routes_take_a_draft_to_a_checked_changeset(
    client: AsyncClient, documents: Documents
) -> None:
    name = "Masoor Dal"
    recipe = recipe_id(documents, name)
    assert (await client.get(f"/api/recipes/{recipe}/draft")).json() is None

    started = await client.post(f"/api/recipes/{recipe}/draft", json={})
    assert started.status_code == 200, started.text
    version = started.json()["version"]
    document = published(documents, name) | {"serves": 3}
    saved = await client.put(
        f"/api/recipes/{recipe}/draft/{version}", json={"document": document}
    )
    assert saved.status_code == 200, saved.text

    preview = await client.post(
        "/api/preview", json={"recipe_id": str(recipe), "document": document}
    )
    assert preview.json()["load_error"] is None
    assert preview.json()["answers"]["diet"] in {"vegan", "vegetarian"}

    created = await client.post("/api/changesets", json={"title": "Dal for three"})
    changeset = created.json()["id"]
    added = await client.post(
        f"/api/changesets/{changeset}/recipes", json={"recipe_id": str(recipe)}
    )
    assert added.status_code == 204, added.text
    checked = await client.post(f"/api/changesets/{changeset}/check", json={})
    body = checked.json()
    assert (body["passed"], body["report_current"], body["recipe_count"]) == (
        True,
        True,
        1,
    )
    assert (body["publishing_on"], body["requests"]) == (False, [])
    listed = await client.get("/api/changesets")
    assert [c["title"] for c in listed.json()][:1] == ["Dal for three"]
    # A writer can't ask to publish.
    publish = await client.post(f"/api/changesets/{changeset}/publish", json={})
    assert publish.status_code == 403, publish.text
    me = await client.get("/api/me")
    assert me.json()["can_edit"] is True


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Origin": "https://evil.example"}, 403),
        ({"Origin": ""}, 403),
        ({"Origin": ORIGIN, "Content-Type": "text/plain"}, 415),
    ],
)
async def test_a_write_from_anywhere_but_the_admin_is_refused(
    client: AsyncClient, documents: Documents, headers: dict[str, str], status: int
) -> None:
    recipe = recipe_id(documents, "Dal Tadka")
    response = await client.post(
        f"/api/recipes/{recipe}/draft", content="{}", headers=headers
    )
    assert response.status_code == status
    assert (await client.get(f"/api/recipes/{recipe}/draft")).json() is None


def As(person: Person) -> AccessVerifier:  # noqa: N802  reads as a type
    class Verifier(AccessVerifier):
        def verify(self, token: str) -> Person:
            return person

    return Verifier("t.cloudflareaccess.com", "a" * 64, {}, print)


PHOTO_TOKEN = Person("2" * 32 + ".access", Role.PHOTOS)


@pytest.mark.parametrize(
    ("person", "headers", "status"),
    [
        (PHOTO_TOKEN, {}, 200),
        (PHOTO_TOKEN, {"Cookie": "CF_Authorization=x"}, 403),
        (PHOTO_TOKEN, {"Origin": "https://evil.example"}, 403),
        (WRITER, {}, 403),
    ],
    ids=["script", "script-with-cookie", "script-from-a-site", "person"],
)
async def test_only_a_service_token_writes_without_an_origin(
    engine: AsyncEngine,
    documents: Documents,
    person: Person,
    headers: dict[str, str],
    status: int,
) -> None:
    recipe = recipe_id(documents, "Vangi Bath")
    app = create_admin_app(AdminStore(engine), As(person))
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        started = await client.post(
            f"/api/recipes/{recipe}/draft", json={}, headers=headers
        )
        assert started.status_code == status, started.text
        if status == 200:
            version = started.json()["version"]
            gone = await client.delete(f"/api/recipes/{recipe}/draft/{version}")
            assert gone.status_code == 204, gone.text


async def test_the_picker_lists_the_live_catalog_with_its_units(
    client: AsyncClient, real_catalog: IngredientCatalog
) -> None:
    response = await client.get("/api/ingredients")
    assert response.status_code == 200, response.text
    body = response.json()
    live = {i.id for i in real_catalog.by_id.values() if not i.retired}
    assert {item["id"] for item in body["ingredients"]} == live
    by_id = {item["id"]: item for item in body["ingredients"]}
    assert "tsp" in body["units"]
    assert by_id["mustard-seeds"]["jain"] is True
    assert "mustard" in by_id["mustard-seeds"]["allergens"]
    assert "medium" in by_id["carrot"]["units"]
