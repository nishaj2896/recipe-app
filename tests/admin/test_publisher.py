"""The publisher and publish_changeset() (ADR-0028 phase 3a).

Every write goes through the logins production uses: the admin as
`recipe_admin` (read-only by default), the publisher as `recipe_publisher`.
So these tests also prove the grants: the admin can only ask, and only the
publisher's call of the database function changes what users see.
"""

import asyncio
import copy
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from recipe_app.admin.access import AccessVerifier, Person, Role
from recipe_app.admin.app import create_admin_app
from recipe_app.admin.edit_common import EditError
from recipe_app.admin.editing import Editing
from recipe_app.admin.store import AdminStore
from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.infra import tables
from recipe_app.infra.authoring import read_published, record_versions
from recipe_app.infra.database import READ_WRITE, EngineLimits, create_engine
from recipe_app.infra.documents import Documents, RecipeDocument, load_documents
from recipe_app.infra.serving import NotServingError
from recipe_app.infra.sync import sync
from recipe_app.publisher import (
    changeset_drafts,
    fingerprint,
    publish_pending,
    publish_request,
    refuse_stale,
)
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
PUBLISHER = Person("publisher@example.com", Role.PUBLISHER)
OWNER = Person("owner@example.com", Role.OWNER)

ROLE = """
DO $$
BEGIN
    CREATE ROLE {name} NOLOGIN;
EXCEPTION WHEN duplicate_object THEN NULL;
END
$$
"""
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
        for name in ("recipe_admin", "recipe_publisher"):
            asyncio.run(admin(url, ROLE.format(name=name)))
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
        # The flip (phase 3a): from here the database is the source.
        asyncio.run(admin(url, "UPDATE catalog_state SET recipes_source = 'database'"))
        yield url
    finally:
        drop_database(server, url)


def _as(url: str, role: str, *, read_only: bool) -> AsyncEngine:
    """Connected as `role` from the start: a startup parameter, so no
    rollback can undo it (a SET ROLE inside a transaction would be)."""
    settings = {"role": role}
    if read_only:
        settings["default_transaction_read_only"] = "on"
    return create_async_engine(url, connect_args={"server_settings": settings})


@pytest.fixture
async def admin_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    # As in production: the admin's own engine (with its begin hook and
    # limits) on a login whose transactions are read only by default.
    engine = create_engine(
        database_url,
        EngineLimits(statement_timeout=30, pool_timeout=5, connect_timeout=5),
        server_settings={"role": "recipe_admin", "default_transaction_read_only": "on"},
    )
    yield engine
    await engine.dispose()


@pytest.fixture
async def publisher(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = _as(database_url, "recipe_publisher", read_only=False)
    yield engine
    await engine.dispose()


@pytest.fixture
async def owner(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
def editing(admin_engine: AsyncEngine) -> Editing:
    return Editing(AdminStore(admin_engine))


def _recipe(documents: Documents, name: str) -> tuple[UUID, dict[str, Any]]:
    found = next(r for r in documents.recipes if r.document["name"] == name)
    return UUID(found.id), copy.deepcopy(dict(found.document))


def _coconut_oil(document: dict[str, Any]) -> dict[str, Any]:
    for item in document["ingredients"]:
        if item["id"] == "ghee":
            item["id"] = "coconut-oil"
    document["steps"] = [s.replace("ghee", "coconut oil") for s in document["steps"]]
    return document


def _reworded(document: dict[str, Any]) -> dict[str, Any]:
    document["steps"][-1] = document["steps"][-1].rstrip(".") + ", and serve hot."
    return document


async def _submitted(
    editing: Editing, author: Person, edits: list[tuple[UUID, dict[str, Any]]]
) -> tuple[UUID, list[str]]:
    changeset = await editing.open_changeset(author, "Publisher test")
    for recipe, document in edits:
        version = await editing.start_draft(author, recipe)
        await editing.save_draft(author, recipe, version, document)
        await editing.add_recipe(author, changeset, recipe)
    detail = await editing.submit(author, changeset)
    return changeset, list(detail.changeset.report["looser_lines"])  # type: ignore[index]


async def _request(
    admin_engine: AsyncEngine, changeset: UUID, person: Person, reason: str = ""
) -> UUID:
    async with admin_engine.execution_options(
        **{READ_WRITE: True}
    ).begin() as connection:
        request: UUID = (
            await connection.execute(
                insert(tables.publish_requests)
                .values(
                    changeset_id=changeset,
                    requested_by=person.email,
                    requested_at=datetime.now(UTC),
                    reason=reason,
                )
                .returning(tables.publish_requests.c.id)
            )
        ).scalar_one()
    return request


async def _execute(engine: AsyncEngine, statement: Any) -> None:
    # Read write explicitly: the admin's login is read only by default. The
    # other engines here have no begin hook, and don't need one.
    async with engine.execution_options(**{READ_WRITE: True}).begin() as connection:
        await connection.execute(statement)


def _now() -> datetime:
    return datetime.now(UTC)


async def _row(owner: AsyncEngine, table: Any, *where: Any) -> Any:
    async with owner.connect() as connection:
        return (await connection.execute(select(table).where(*where))).one()


async def test_a_reviewed_change_goes_live_with_its_versions_log_and_audit(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Vegetable Upma")
    changeset, lines = await _submitted(
        editing, WRITER, [(recipe, _coconut_oil(document))]
    )
    assert lines
    for line in lines:
        await editing.tick(REVIEWER, changeset, line, "")
    request = await _request(admin_engine, changeset, PUBLISHER)

    [outcome] = await publish_pending(publisher)

    assert outcome.published, outcome.message
    assert outcome.request == request
    # What users read: the read model now has the edit.
    async with owner.connect() as connection:
        live = (
            await connection.execute(
                select(tables.recipes.c.diet).where(tables.recipes.c.id == recipe)
            )
        ).scalar_one()
        ingredients = (
            await connection.scalars(
                select(tables.recipe_ingredients.c.ingredient_id)
                .where(tables.recipe_ingredients.c.recipe_id == recipe)
                .order_by(tables.recipe_ingredients.c.position)
            )
        ).all()
        steps = (
            await connection.scalars(
                select(tables.recipe_steps.c.text)
                .where(tables.recipe_steps.c.recipe_id == recipe)
                .order_by(tables.recipe_steps.c.position)
            )
        ).all()
        versions = (
            await connection.execute(
                select(
                    tables.recipe_versions.c.version,
                    tables.recipe_versions.c.status,
                    tables.recipe_versions.c.publisher,
                )
                .where(tables.recipe_versions.c.recipe_id == recipe)
                .order_by(tables.recipe_versions.c.version)
            )
        ).all()
        head = (
            await connection.execute(
                select(tables.recipe_heads.c.published_version).where(
                    tables.recipe_heads.c.id == recipe
                )
            )
        ).scalar_one()
        published = await read_published(connection)
        audit = (
            await connection.execute(
                select(tables.audit_log.c.entity, tables.audit_log.c.actor).where(
                    tables.audit_log.c.action == "publish"
                )
            )
        ).all()
    assert live == "vegan"
    assert "coconut-oil" in ingredients
    assert "ghee" not in ingredients
    assert steps == document["steps"]
    assert [(v.version, v.status, v.publisher) for v in versions] == [
        (1, "superseded", "git import"),
        (2, "published", PUBLISHER.email),
    ]
    assert head == 2
    assert next(r for r in published.recipes if r.id == str(recipe)).document == (
        document
    )
    assert sorted(audit) == [
        ("changeset", PUBLISHER.email),
        ("recipe", PUBLISHER.email),
    ]
    log = await _row(
        owner, tables.publish_log, tables.publish_log.c.counter == outcome.counter
    )
    assert log.recipe_ids == [recipe]
    done = await _row(
        owner, tables.publish_requests, tables.publish_requests.c.id == request
    )
    assert (done.status, done.publish_counter) == ("published", outcome.counter)
    assert done.finished_at is not None
    cs = await _row(owner, tables.changesets, tables.changesets.c.id == changeset)
    assert cs.status == "published"


async def test_an_unconfirmed_looser_line_is_refused_and_nothing_changes(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Broken Wheat Upma")
    changeset, lines = await _submitted(
        editing, WRITER, [(recipe, _coconut_oil(document))]
    )
    await editing.tick(REVIEWER, changeset, lines[0], "")
    assert len(lines) > 1
    request = await _request(admin_engine, changeset, PUBLISHER)

    [outcome] = await publish_pending(publisher)

    assert not outcome.published
    assert "not confirmed" in outcome.message
    refused = await _row(
        owner, tables.publish_requests, tables.publish_requests.c.id == request
    )
    assert (refused.status, refused.outcome) == ("refused", outcome.message)
    head = await _row(owner, tables.recipe_heads, tables.recipe_heads.c.id == recipe)
    assert head.published_version == 1
    cs = await _row(owner, tables.changesets, tables.changesets.c.id == changeset)
    assert cs.status == "submitted"


async def test_no_one_publishes_their_own_work_but_with_a_reason(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Rava Upma")
    changeset, lines = await _submitted(editing, OWNER, [(recipe, _reworded(document))])
    assert lines == []
    with pytest.raises(EditError, match="say why"):
        await editing.request_publish(OWNER, changeset, " ")

    # The database refuses it too, if the admin's own check were skipped.
    await _request(admin_engine, changeset, OWNER)
    [own] = await publish_pending(publisher)
    assert not own.published
    assert "needs a reason" in own.message

    await _request(admin_engine, changeset, OWNER, "Only one person on the team")
    [reasoned] = await publish_pending(publisher)
    assert reasoned.published, reasoned.message


async def test_publishing_is_off_while_recipes_come_from_git(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    database_url: str,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Semiya Upma")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    await _request(admin_engine, changeset, PUBLISHER)
    await admin(database_url, "UPDATE catalog_state SET recipes_source = 'git'")
    try:
        [outcome] = await publish_pending(publisher)
    finally:
        await admin(
            database_url, "UPDATE catalog_state SET recipes_source = 'database'"
        )
    assert not outcome.published
    assert "still come from Git" in outcome.message


async def test_the_function_refuses_rows_or_versions_it_was_not_shown(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Oats Upma")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    request = await _request(admin_engine, changeset, PUBLISHER)
    async with publisher.begin() as connection:
        await connection.execute(
            update(tables.publish_requests)
            .where(tables.publish_requests.c.id == request)
            .values(status="running", started_at=datetime.now(UTC))
        )
        digest = (
            await connection.execute(
                select(tables.changesets.c.looser_digest).where(
                    tables.changesets.c.id == changeset
                )
            )
        ).scalar_one()

    async def call(fingerprint_: str, rows: str) -> None:
        async with publisher.begin() as connection:
            await connection.execute(
                text("SELECT publish_changeset(:r, :f, :d, CAST(:rows AS jsonb))"),
                {"r": request, "f": fingerprint_, "d": digest, "rows": rows},
            )

    with pytest.raises(DBAPIError, match="not the versions in changeset"):
        await call("0" * 64, "{}")

    async with publisher.connect() as connection:
        drafts = await changeset_drafts(connection, changeset)
    with pytest.raises(DBAPIError, match="not the recipes of changeset"):
        await call(fingerprint(drafts), f'{{"recipes": [{{"id": "{UUID(int=1)}"}}]}}')

    # The real call still works afterwards: nothing above changed anything.
    outcome = await publish_request(publisher, request)
    assert outcome.published, outcome.message


async def test_only_the_publisher_moves_a_request_and_only_the_function_publishes(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Lilva Poha")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    request = await _request(admin_engine, changeset, PUBLISHER)

    def move(**values: Any) -> Any:
        return (
            update(tables.publish_requests)
            .where(tables.publish_requests.c.id == request)
            .values(**values)
        )

    # The admin can only ask.
    with pytest.raises(DBAPIError, match=r"permission denied|may only ask"):
        await _execute(admin_engine, move(status="running"))
    with pytest.raises(DBAPIError, match="permission denied"):
        await _execute(
            admin_engine,
            text("SELECT publish_changeset(:r, '', '', '{}')").bindparams(r=request),
        )
    # The publisher can't mark a publish itself, nor write what users read.
    with pytest.raises(DBAPIError, match="permission denied"):
        await _execute(publisher, move(publish_counter=1))
    with pytest.raises(DBAPIError, match="can't move from pending to published"):
        await _execute(publisher, move(status="published"))
    with pytest.raises(DBAPIError, match="permission denied"):
        await _execute(
            publisher,
            update(tables.recipes)
            .where(tables.recipes.c.id == recipe)
            .values(name="Changed"),
        )
    [outcome] = await publish_pending(publisher)
    assert outcome.published, outcome.message
    with pytest.raises(DBAPIError, match="finished publish request"):
        await _execute(publisher, move(outcome="rewritten"))


async def test_a_tick_by_an_author_without_a_reason_does_not_count(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Jeera Rice")
    changeset, lines = await _submitted(
        editing, WRITER, [(recipe, _coconut_oil(document))]
    )
    assert lines
    digest = (await editing.detail(changeset)).changeset.looser_digest
    # Straight into the table as the admin's login, past the admin's own
    # check: the writer confirms their own change, with no reason.
    for line in lines:
        await _execute(
            admin_engine,
            insert(tables.changeset_ticks).values(
                changeset_id=changeset,
                line=line,
                looser_digest=digest,
                actor=WRITER.email,
                at=datetime.now(UTC),
                reason="",
            ),
        )
    await _request(admin_engine, changeset, PUBLISHER)

    [refused] = await publish_pending(publisher)
    assert not refused.published
    assert "not confirmed by a reviewer" in refused.message


async def test_a_request_a_dead_run_left_running_is_refused_and_can_be_asked_again(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Ghee Rice")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    stuck = await _request(admin_engine, changeset, PUBLISHER)
    # A run claimed it an hour ago, then died.
    await _execute(
        publisher,
        update(tables.publish_requests)
        .where(tables.publish_requests.c.id == stuck)
        .values(status="running", started_at=text("now() - interval '1 hour'")),
    )
    # One in flight per changeset: no new request while it looks running.
    with pytest.raises(DBAPIError, match="in_flight"):
        await _request(admin_engine, changeset, PUBLISHER)

    assert await publish_pending(publisher) == []

    done = await _row(
        owner, tables.publish_requests, tables.publish_requests.c.id == stuck
    )
    assert done.status == "refused"
    assert "stopped before it finished" in done.outcome
    await _request(admin_engine, changeset, PUBLISHER)
    [outcome] = await publish_pending(publisher)
    assert outcome.published, outcome.message


async def test_a_request_still_being_published_is_not_swept(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Phulka")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    request = await _request(admin_engine, changeset, PUBLISHER)
    await _execute(
        publisher,
        update(tables.publish_requests)
        .where(tables.publish_requests.c.id == request)
        .values(status="running", started_at=datetime.now(UTC)),
    )

    assert await refuse_stale(publisher) == 0

    row = await _row(
        owner, tables.publish_requests, tables.publish_requests.c.id == request
    )
    assert row.status == "running"
    assert (await publish_request(publisher, request)).published


async def test_the_admin_asks_only_for_a_publish_that_can_go_through(
    editing: Editing,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    database_url: str,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Vegetable Pulao")
    changeset, lines = await _submitted(
        editing, PUBLISHER, [(recipe, _coconut_oil(document))]
    )
    assert lines

    with pytest.raises(EditError, match="can't publish"):
        await editing.request_publish(WRITER, changeset, "")
    with pytest.raises(EditError, match="still need a reviewer"):
        await editing.request_publish(OWNER, changeset, "")
    for line in lines:
        await editing.tick(REVIEWER, changeset, line, "")
    with pytest.raises(EditError, match="Someone else must publish"):
        await editing.request_publish(PUBLISHER, changeset, "I checked it")
    await admin(database_url, "UPDATE catalog_state SET recipes_source = 'git'")
    try:
        with pytest.raises(EditError, match="Publishing is off"):
            await editing.request_publish(OWNER, changeset, "")
    finally:
        await admin(
            database_url, "UPDATE catalog_state SET recipes_source = 'database'"
        )

    detail = await editing.request_publish(OWNER, changeset, "")
    assert detail.publishing_on
    assert [(r.requested_by, r.status) for r in detail.requests] == [
        (OWNER.email, "pending")
    ]
    # Asking again while it waits keeps the one request (the route starts
    # the job again); while it runs, asking again is refused.
    again = await editing.request_publish(OWNER, changeset, "")
    assert [r.status for r in again.requests] == ["pending"]
    requests = tables.publish_requests
    mine = requests.c.changeset_id == changeset
    async with owner.begin() as connection:
        await connection.execute(
            update(requests).where(mine).values(status="running", started_at=_now())
        )
    try:
        with pytest.raises(EditError, match="being published right now"):
            await editing.request_publish(OWNER, changeset, "")
    finally:
        async with owner.begin() as connection:
            await connection.execute(
                update(requests)
                .where(mine)
                .values(status="refused", finished_at=_now(), outcome="test")
            )
    detail = await editing.request_publish(OWNER, changeset, "")
    assert [r.status for r in detail.requests] == ["refused", "pending"]

    [outcome] = await publish_pending(publisher)
    assert outcome.published, outcome.message
    detail = await editing.detail(changeset)
    assert detail.changeset.status == "published"
    assert [(r.status, r.publish_counter) for r in detail.requests] == [
        ("refused", None),
        ("published", outcome.counter),
    ]


async def test_a_failing_serving_check_leaves_requests_pending(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Matar Pulao")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    request = await _request(admin_engine, changeset, PUBLISHER)

    def rolling_out() -> None:
        raise NotServingError("a deploy of the API is rolling out")

    with pytest.raises(NotServingError):
        await publish_pending(publisher, rolling_out)
    row = await _row(
        owner, tables.publish_requests, tables.publish_requests.c.id == request
    )
    assert row.status == "pending"
    [outcome] = await publish_pending(publisher, lambda: None)
    assert outcome.published, outcome.message


class AsOwner(AccessVerifier):
    def verify(self, token: str) -> Person:
        return OWNER


@pytest.mark.parametrize("fails", [False, True])
async def test_asking_to_publish_starts_the_publisher_and_survives_if_it_cannot(
    editing: Editing,
    admin_engine: AsyncEngine,
    documents: Documents,
    fails: bool,
) -> None:
    recipe, document = _recipe(documents, "Lilva Pulao" if fails else "Pudina Pulao")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    started: list[bool] = []

    def start() -> None:
        started.append(True)
        if fails:
            raise OSError("Cloud Run said no")

    app = create_admin_app(
        AdminStore(admin_engine),
        AsOwner("t.cloudflareaccess.com", "a" * 64, {}, print),
        start_publisher=start,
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
            f"/api/changesets/{changeset}/publish", json={"reason": ""}
        )
        # Pressing Publish again while the request waits starts the job
        # again, so a failed start or a refused run is never stuck.
        again = await client.post(
            f"/api/changesets/{changeset}/publish", json={"reason": ""}
        )

    assert response.status_code == 200, response.text
    assert again.status_code == 200, again.text
    assert [r["status"] for r in again.json()["requests"]] == ["pending"]
    assert started == [True, True]


async def test_each_publish_starts_the_backup_and_a_failed_start_keeps_the_publish(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    documents: Documents,
) -> None:
    started: list[int] = []

    def start(counter: int) -> None:
        started.append(counter)
        raise OSError("GitHub is down")

    mine = []
    for name in ("Methi Dal", "Khatti Dal"):
        recipe, document = _recipe(documents, name)
        changeset, _ = await _submitted(
            editing, WRITER, [(recipe, _reworded(document))]
        )
        mine.append(await _request(admin_engine, changeset, PUBLISHER))

    # Other tests' requests may still be pending in this database.
    outcomes = await publish_pending(publisher, None, start)

    assert started == [o.counter for o in outcomes if o.published]
    assert [o.published for o in outcomes if o.request in mine] == [True, True]


async def _git_publishes(
    owner: AsyncEngine, documents: Documents, recipe: UUID, document: dict[str, Any]
) -> int:
    """A new published version from Git, as `db sync` writes during the
    parallel run, while a draft of the recipe is open."""
    found = next(r for r in documents.recipes if UUID(r.id) == recipe)
    entry = RecipeDocument(found.id, found.file, found.position, document)
    async with owner.begin() as connection:
        await record_versions(
            connection, Documents([entry], []), content_hash="0" * 64, now=_now()
        )
        version = await connection.scalar(
            select(tables.recipe_heads.c.published_version).where(
                tables.recipe_heads.c.id == recipe
            )
        )
    assert isinstance(version, int)
    return version


def _first_step_reworded(document: dict[str, Any]) -> dict[str, Any]:
    document["steps"][0] = (
        "First, " + document["steps"][0][0].lower() + document["steps"][0][1:]
    )
    return document


async def test_an_out_of_date_draft_is_carried_and_keeps_its_authors(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Gatta Pulao")
    changeset = await editing.open_changeset(WRITER, "Carry test")
    old = await editing.start_draft(WRITER, recipe)
    await editing.save_draft(WRITER, recipe, old, _reworded(copy.deepcopy(document)))
    await editing.add_recipe(WRITER, changeset, recipe)
    # A publisher also saved into the draft, so they wrote part of it.
    mine = _reworded(copy.deepcopy(document))
    mine["serves"] = int(mine["serves"]) + 1
    await editing.save_draft(PUBLISHER, recipe, old, mine)
    based_on = (await editing.draft_of(recipe)).based_on  # type: ignore[union-attr]
    live = await _git_publishes(
        owner, documents, recipe, _first_step_reworded(copy.deepcopy(document))
    )
    assert live > based_on

    with pytest.raises(EditError, match="Gatta Pulao was published again"):
        await editing.submit(WRITER, changeset)
    new, carried = await editing.carry_draft(WRITER, recipe, old)

    draft = await editing.draft_of(recipe)
    assert draft is not None
    assert (draft.version, draft.based_on, draft.changeset_id) == (new, live, changeset)
    assert new > live
    assert draft.document["steps"][0].startswith("First, ")
    assert draft.document["steps"][-1].endswith("and serve hot.")
    assert draft.document["serves"] == mine["serves"]
    assert carried.theirs == ["steps.1"]
    assert set(carried.mine) == {"serves", f"steps.{len(mine['steps'])}"}
    with pytest.raises(EditError, match="already up to date"):
        await editing.carry_draft(WRITER, recipe, new)

    await editing.submit(WRITER, changeset)
    # Carrying didn't make the publisher's save disappear: they still
    # count as an author, in the admin and in publish_changeset().
    with pytest.raises(EditError, match="Someone else must publish"):
        await editing.request_publish(PUBLISHER, changeset, "")
    request = await _request(admin_engine, changeset, PUBLISHER)
    await _execute(
        publisher,
        update(tables.publish_requests)
        .where(tables.publish_requests.c.id == request)
        .values(status="running", started_at=_now()),
    )
    outcome = await publish_request(publisher, request)
    assert not outcome.published
    assert "needs a reason" in outcome.message
    owners = await editing.request_publish(OWNER, changeset, "")
    assert owners.requests[-1].status == "pending"


async def test_a_submitted_out_of_date_changeset_is_carried_to_a_new_one(
    editing: Editing,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    stale, stale_document = _recipe(documents, "Chole Pulao")
    current, current_document = _recipe(documents, "Rajma Pulao")
    changeset, _ = await _submitted(
        editing,
        WRITER,
        [
            (stale, _reworded(copy.deepcopy(stale_document))),
            (current, _reworded(copy.deepcopy(current_document))),
        ],
    )
    with pytest.raises(EditError, match="up to date"):
        await editing.carry_changeset(WRITER, changeset)
    live = await _git_publishes(
        owner, documents, stale, _first_step_reworded(copy.deepcopy(stale_document))
    )
    with pytest.raises(EditError, match="opened this changeset or a reviewer"):
        await editing.carry_changeset(
            Person("other@example.com", Role.WRITER), changeset
        )

    carried_to = await editing.carry_changeset(WRITER, changeset)

    assert (await editing.detail(changeset)).changeset.status == "withdrawn"
    detail = await editing.detail(carried_to)
    assert detail.changeset.status == "open"
    assert detail.changeset.title == "Publisher test (updated)"
    by_recipe = {d.recipe_id: d for d in detail.drafts}
    assert by_recipe[stale].based_on == live
    assert by_recipe[stale].document["steps"][0].startswith("First, ")
    assert by_recipe[stale].document["steps"][-1].endswith("and serve hot.")
    assert by_recipe[current].document["steps"][-1].endswith("and serve hot.")
    assert all(d.status == "draft" for d in detail.drafts)
    # The new changeset is checked and reviewed again from the start.
    submitted = await editing.submit(WRITER, carried_to)
    assert submitted.changeset.status == "submitted"


async def test_the_publish_log_names_the_changeset_and_its_versions(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Soya Pulao")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    request = await _request(admin_engine, changeset, PUBLISHER)
    await _execute(
        publisher,
        update(tables.publish_requests)
        .where(tables.publish_requests.c.id == request)
        .values(status="running", started_at=_now()),
    )
    outcome = await publish_request(publisher, request)
    assert outcome.published, outcome.message
    version = (await editing.detail(changeset)).drafts[0].version

    app = create_admin_app(
        AdminStore(admin_engine), AsOwner("t.cloudflareaccess.com", "a" * 64, {}, print)
    )
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        response = await client.get("/api/publish-log", params={"limit": 100})
        older = await client.get(
            "/api/publish-log", params={"before": outcome.counter, "limit": 100}
        )
        found = await client.get(
            "/api/publish-log", params={"recipe": "soya pul", "source": "changeset"}
        )
        from_git = await client.get(
            "/api/publish-log", params={"recipe": "soya pul", "source": "git"}
        )
        bad = await client.get("/api/publish-log", params={"source": "other"})
        nothing = await client.get("/api/publish-log", params={"recipe": "zzzz"})

    assert response.status_code == 200, response.text
    entries = {e["counter"]: e for e in response.json()}
    mine = entries[outcome.counter]
    assert mine["changeset_title"] == "Publisher test"
    assert mine["actor"] == PUBLISHER.email
    assert mine["recipe_count"] == 1
    assert mine["recipes"] == [
        {"id": str(recipe), "name": "Soya Pulao", "version": version}
    ]
    # The Git import is in the log too, with no changeset, its recipes counted.
    first = min(entries.values(), key=lambda e: e["counter"])
    assert first["changeset_id"] is None
    assert first["recipe_count"] == len(documents.recipes)
    assert len(first["recipes"]) == 3
    assert all(e["counter"] < outcome.counter for e in older.json())
    assert [e["counter"] for e in found.json()] == [outcome.counter]
    assert all(e["changeset_id"] is None for e in from_git.json())
    assert from_git.json()
    assert bad.status_code == 422
    assert nothing.json() == []


async def test_the_editor_sees_an_out_of_date_draft_and_what_carrying_does(
    editing: Editing,
    admin_engine: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Masoor Pulao")
    version = await editing.start_draft(WRITER, recipe)
    await editing.save_draft(
        WRITER, recipe, version, _reworded(copy.deepcopy(document))
    )
    live = await _git_publishes(
        owner, documents, recipe, _first_step_reworded(copy.deepcopy(document))
    )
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
        draft = (await client.get(f"/api/recipes/{recipe}/draft")).json()
        preview = await client.get(f"/api/recipes/{recipe}/draft/{version}/carry")
        carried = await client.post(
            f"/api/recipes/{recipe}/draft/{version}/carry", json={}
        )
        after = (await client.get(f"/api/recipes/{recipe}/draft")).json()

    assert draft["published_version"] == live
    assert draft["based_on"] < live
    assert draft["carried"] is None
    steps = len(document["steps"])
    assert preview.json() == {
        "mine": [f"steps.{steps}"],
        "theirs": ["steps.1"],
        "both": [],
        "conflicts": [],
    }
    assert carried.status_code == 200, carried.text
    assert after["version"] == carried.json()["version"]
    assert after["based_on"] == after["published_version"] == live
    assert after["carried"]["from_version"] == version
    assert after["carried"]["theirs"] == ["steps.1"]


async def test_a_carry_with_conflicts_is_looked_at_before_submit(
    editing: Editing,
    admin_engine: AsyncEngine,
    owner: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Chana Pulao")
    changeset = await editing.open_changeset(WRITER, "Conflict test")
    version = await editing.start_draft(WRITER, recipe)
    mine = copy.deepcopy(document)
    mine["steps"][0] = "To start, " + mine["steps"][0][0].lower() + mine["steps"][0][1:]
    await editing.save_draft(WRITER, recipe, version, mine)
    await editing.add_recipe(WRITER, changeset, recipe)
    published = _first_step_reworded(copy.deepcopy(document))
    await _git_publishes(owner, documents, recipe, published)

    new, carried = await editing.carry_draft(WRITER, recipe, version)

    assert carried.both == ["steps.1"]
    assert carried.conflicts == [
        {"places": ["steps.1"], "published": [published["steps"][0]]}
    ]
    draft = await editing.draft_of(recipe)
    assert draft is not None
    assert draft.carried is not None
    assert draft.carried["conflicts"] == carried.conflicts
    assert draft.carried["checked"] is False
    with pytest.raises(EditError, match="Look at each one"):
        await editing.submit(WRITER, changeset)

    await editing.check_carry(WRITER, recipe, new)

    draft = await editing.draft_of(recipe)
    assert draft is not None
    assert draft.carried is not None
    assert draft.carried["checked"] is True
    submitted = await editing.submit(WRITER, changeset)
    assert submitted.changeset.status == "submitted"


async def test_checking_a_carry_needs_one_with_conflicts(
    editing: Editing, documents: Documents
) -> None:
    recipe, _ = _recipe(documents, "Kala Chana Pulao")
    version = await editing.start_draft(WRITER, recipe)
    with pytest.raises(EditError, match="no conflicts"):
        await editing.check_carry(WRITER, recipe, version)


PHOTOS = Person("0" * 32 + ".access", Role.PHOTOS)


async def test_the_photo_token_can_change_only_photos(
    editing: Editing, documents: Documents
) -> None:
    recipe, document = _recipe(documents, "Kashmiri Pulao")
    changeset = await editing.open_changeset(PHOTOS, "Redo 400-410")
    version = await editing.start_draft(PHOTOS, recipe)
    photo = copy.deepcopy(document)
    photo["image"] = {
        "version": "0123456789ab",
        "sizes": [400, 800],
        "alt": "Matar pulao",
    }
    renamed = {**photo, "name": "Green Pea Pulao"}

    with pytest.raises(EditError, match="only change a recipe's photo"):
        await editing.save_draft(PHOTOS, recipe, version, renamed)
    await editing.save_draft(PHOTOS, recipe, version, photo)
    await editing.add_recipe(PHOTOS, changeset, recipe)

    submitted = await editing.submit(PHOTOS, changeset)
    assert submitted.changeset.status == "submitted"
    with pytest.raises(EditError, match="can't confirm"):
        await editing.tick(PHOTOS, changeset, "anything", "")


async def test_the_photo_token_cant_carry_someone_elses_edits(
    editing: Editing, documents: Documents
) -> None:
    recipe, document = _recipe(documents, "Egg Pulao")
    version = await editing.start_draft(WRITER, recipe)
    await editing.save_draft(
        WRITER, recipe, version, _reworded(copy.deepcopy(document))
    )
    changeset = await editing.open_changeset(PHOTOS, "Redo 411")

    with pytest.raises(EditError, match="Someone else started this draft"):
        await editing.add_recipe(PHOTOS, changeset, recipe)
    with pytest.raises(EditError, match="Someone else started this draft"):
        await editing.save_draft(
            PHOTOS, recipe, version, _reworded(copy.deepcopy(document))
        )


PHOTO = {"version": "0123456789ab", "sizes": [400, 800], "alt": "A plate of rice"}


async def test_the_photo_token_cant_overwrite_or_discard_a_persons_draft(
    editing: Editing, documents: Documents
) -> None:
    recipe, document = _recipe(documents, "Lemon Rice")
    version = await editing.start_draft(WRITER, recipe)
    mine = _reworded(copy.deepcopy(document))
    await editing.save_draft(WRITER, recipe, version, mine)

    with pytest.raises(EditError, match="Someone else started this draft"):
        await editing.save_draft(PHOTOS, recipe, version, {**document, "image": PHOTO})
    with pytest.raises(EditError, match="Someone else started this draft"):
        await editing.discard_draft(PHOTOS, recipe, version)

    draft = await editing.draft_of(recipe)
    assert draft is not None
    assert draft.version == version
    assert draft.document == mine


async def test_the_photo_token_cant_change_a_persons_changeset(
    editing: Editing, documents: Documents
) -> None:
    recipe, document = _recipe(documents, "Curd Rice")
    version = await editing.start_draft(WRITER, recipe)
    await editing.save_draft(WRITER, recipe, version, {**document, "image": PHOTO})
    changeset = await editing.open_changeset(WRITER, "Curd rice photo")
    await editing.add_recipe(WRITER, changeset, recipe)

    refused = "Someone else started this changeset"
    with pytest.raises(EditError, match=refused):
        await editing.rename(PHOTOS, changeset, "Mine now")
    with pytest.raises(EditError, match=refused):
        await editing.remove_recipe(PHOTOS, changeset, recipe)
    with pytest.raises(EditError, match=refused):
        await editing.check(PHOTOS, changeset)
    with pytest.raises(EditError, match=refused):
        await editing.submit(PHOTOS, changeset)
    with pytest.raises(EditError, match="withdraw"):
        await editing.withdraw(PHOTOS, changeset)
    with pytest.raises(EditError, match="can't carry a draft"):
        await editing.carry_draft(PHOTOS, recipe, version)
    with pytest.raises(EditError, match="can't update a changeset"):
        await editing.carry_changeset(PHOTOS, changeset)
    with pytest.raises(EditError, match="can't look at a carry"):
        await editing.check_carry(PHOTOS, recipe, version)

    detail = await editing.detail(changeset)
    assert detail.changeset.title == "Curd rice photo"
    assert detail.changeset.status == "open"


async def test_only_a_person_can_confirm_a_carrys_conflicts(
    editing: Editing, documents: Documents
) -> None:
    recipe, _ = _recipe(documents, "Tomato Rice")
    version = await editing.start_draft(WRITER, recipe)
    token = Person("1" * 32 + ".access", Role.WRITER)
    with pytest.raises(EditError, match="Only a person"):
        await editing.check_carry(token, recipe, version)


@pytest.mark.parametrize(
    "image",
    [
        {**PHOTO, "url": "https://example.com/x.jpg"},
        {**PHOTO, "version": "../../evil00"},
        {**PHOTO, "sizes": [400]},
        {**PHOTO, "alt": ""},
        "https://example.com/x.jpg",
    ],
    ids=["extra-field", "bad-version", "missing-size", "empty-alt", "plain-url"],
)
async def test_the_photo_token_writes_only_a_well_formed_photo(
    editing: Editing, documents: Documents, image: object
) -> None:
    recipe, document = _recipe(documents, "Coconut Rice")
    version = await editing.start_draft(PHOTOS, recipe)
    try:
        with pytest.raises(EditError, match="only change a recipe's photo"):
            await editing.save_draft(
                PHOTOS, recipe, version, {**document, "image": image}
            )
    finally:
        await editing.discard_draft(PHOTOS, recipe, version)


async def test_the_audit_log_lists_every_action_and_can_only_be_read(
    editing: Editing,
    admin_engine: AsyncEngine,
    publisher: AsyncEngine,
    documents: Documents,
) -> None:
    recipe, document = _recipe(documents, "Soya Pulao")
    changeset, _ = await _submitted(editing, WRITER, [(recipe, _reworded(document))])
    request = await _request(admin_engine, changeset, PUBLISHER)
    await _execute(
        publisher,
        update(tables.publish_requests)
        .where(tables.publish_requests.c.id == request)
        .values(status="running", started_at=_now()),
    )
    assert (await publish_request(publisher, request)).published

    app = create_admin_app(
        AdminStore(admin_engine), AsOwner("t.cloudflareaccess.com", "a" * 64, {}, print)
    )
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        newest = await client.get("/api/audit-log", params={"limit": 20})
        by_name = await client.get("/api/audit-log", params={"q": "soya pul"})
        by_set = await client.get("/api/audit-log", params={"q": "publisher test"})
        mine = await client.get(
            "/api/audit-log", params={"person": WRITER.email, "action": "save draft"}
        )
        changesets = await client.get("/api/audit-log", params={"entity": "changeset"})
        recent = await client.get("/api/audit-log", params={"days": 1, "limit": 100})
        filters = await client.get("/api/audit-log/filters")
        bad = await client.get("/api/audit-log", params={"action": "drop table"})
        nothing = await client.get("/api/audit-log", params={"q": "zzzz"})
        page = newest.json()
        older = await client.get(
            "/api/audit-log", params={"before": page[-1]["id"], "limit": 20}
        )
        sheet = await client.get("/api/audit-log.csv", params={"q": "soya pul"})

    assert newest.status_code == 200, newest.text
    # Newest first, and the publish itself is the newest line.
    ids = [e["id"] for e in page]
    assert ids == sorted(ids, reverse=True)
    assert page[0]["action"] == "publish"
    assert page[0]["entity"] == "changeset"
    assert page[0]["name"] == "Publisher test"
    assert all(e["id"] < page[-1]["id"] for e in older.json())
    # A recipe line carries the recipe's name and the changeset it belongs to.
    lines = by_name.json()
    actions = {e["action"] for e in lines}
    assert {"start draft", "save draft", "publish"} <= actions
    assert all(e["name"] == "Soya Pulao" for e in lines)
    published = next(e for e in lines if e["action"] == "publish")
    assert published["changeset_title"] == "Publisher test"
    assert any(e["entity"] == "changeset" for e in by_set.json())
    assert mine.json()
    assert all(
        e["actor"] == WRITER.email and e["action"] == "save draft" for e in mine.json()
    )
    assert changesets.json()
    assert all(e["entity"] == "changeset" for e in changesets.json())
    assert recent.json()
    assert WRITER.email in filters.json()["people"]
    assert "publish" in filters.json()["actions"]
    assert bad.status_code == 422
    assert nothing.json() == []
    assert sheet.status_code == 200
    assert sheet.headers["content-type"].startswith("text/csv")
    assert "attachment" in sheet.headers["content-disposition"]
    rows = sheet.text.splitlines()
    assert rows[0].startswith("id,at,actor,action")
    assert any("Soya Pulao" in row for row in rows[1:])
    assert "after_sha256" in rows[0]

    # Only the owner reads it.
    class AsWriter(AccessVerifier):
        def verify(self, token: str) -> Person:
            return WRITER

    writer_app = create_admin_app(
        AdminStore(admin_engine),
        AsWriter("t.cloudflareaccess.com", "a" * 64, {}, print),
    )
    async with AsyncClient(
        transport=ASGITransport(app=writer_app),
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        for path in ("/api/audit-log", "/api/audit-log/filters", "/api/audit-log.csv"):
            refused = await client.get(path)
            assert refused.status_code == 403, path

    # The admin login can read the log but never change it.
    with pytest.raises(DBAPIError):
        async with admin_engine.execution_options(
            **{READ_WRITE: True}
        ).begin() as connection:
            await connection.execute(text("DELETE FROM audit_log"))


async def test_the_audit_csv_refuses_rather_than_cut_off(
    admin_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from recipe_app.admin import app as admin_app

    monkeypatch.setattr(admin_app, "AUDIT_CSV_LIMIT", 2)
    app = create_admin_app(
        AdminStore(admin_engine), AsOwner("t.cloudflareaccess.com", "a" * 64, {}, print)
    )
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        response = await client.get("/api/audit-log.csv")

    # The Git import alone writes a line per recipe and ingredient.
    assert response.status_code == 422
    assert "Narrow the filters" in response.text


def test_a_csv_cell_never_starts_a_formula() -> None:
    from recipe_app.admin.app import _csv_cell

    assert _csv_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert _csv_cell("@sum") == "'@sum"
    assert _csv_cell("Soya Pulao") == "Soya Pulao"
