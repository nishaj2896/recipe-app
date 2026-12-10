"""The recipe publisher (ADR-0028 rule 4): the only caller of
`publish_changeset()`, and so the trust boundary for food safety.

It takes nothing from the admin but a changeset id in `publish_requests`. For
each pending request it reads the changeset's versions and the live catalog
from the database itself, under the same lock as `db sync`, runs every check
the admin ran (the loader, the content rules and the food-safety diff) again
with its own code, computes the read-model rows with the loader `db sync`
uses, and hands them to the database function with the fingerprint of what it
checked. If anything fails, nothing changes and the request records why.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from recipe_app.admin.checks import Draft, book_with, check_changeset
from recipe_app.domain.catalog import CatalogError, parse_catalog
from recipe_app.domain.nutrition import NutritionError, parse_nutrition, with_nutrition
from recipe_app.domain.recipe import RecipeError
from recipe_app.infra import tables
from recipe_app.infra.authoring import read_published
from recipe_app.infra.canonical_toml import CanonicalError
from recipe_app.infra.documents import (
    CATALOG_FILE,
    NUTRIENTS_FILE,
    WEIGHTS_FILE,
    export_files,
)
from recipe_app.infra.sync import SYNC_LOCK_KEY, recipe_rows

logger = logging.getLogger(__name__)

# An outcome is shown on the admin's timeline; keep it to a readable length.
MAX_OUTCOME = 600
# A request still running this long after it was claimed belongs to a run
# that died between claiming it and finishing (a publish takes seconds).
STALE_AFTER = timedelta(minutes=10)
STALE_OUTCOME = (
    "The publisher stopped before it finished. Nothing was published; "
    "ask to publish again."
)


class RefusedError(Exception):
    """A publish the publisher won't do, with the reason the admin shows."""


@dataclass(frozen=True, slots=True)
class Outcome:
    request: UUID
    published: bool
    message: str
    counter: int | None = None


def fingerprint(drafts: Sequence[Draft]) -> str:
    """What publish_changeset() recomputes from the database: each version
    and the published version it replaces, sorted by recipe id."""
    joined = ",".join(
        f"{d.recipe_id}:{d.version}:{d.sha256}:{d.based_on_sha256}"
        for d in sorted(drafts, key=lambda d: d.recipe_id)
    )
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


async def publish_pending(
    engine: AsyncEngine,
    guard: Callable[[], object] | None = None,
    after_publish: Callable[[int], object] | None = None,
) -> list[Outcome]:
    """Work through every pending request, oldest first, one at a time,
    after closing any request a dead run left running.

    `guard` runs before each claim and raises to stop (infra.serving: the
    publisher's build must be the one serving). Requests it leaves unclaimed
    stay pending: the deploy run starts the job after every rollout, and
    pressing Publish again starts it too.
    """
    await refuse_stale(engine)
    outcomes = []
    while True:
        if guard is not None:
            guard()
        request = await _claim(engine)
        if request is None:
            break
        outcome = await publish_request(engine, request)
        outcomes.append(outcome)
        if outcome.counter is not None and after_publish is not None:
            try:
                await asyncio.to_thread(after_publish, outcome.counter)
            except Exception:
                logger.exception(
                    "publish #%s: the backup did not start", outcome.counter
                )
    return outcomes


async def publish_request(engine: AsyncEngine, request: UUID) -> Outcome:
    """Publish one running request, or record why not."""
    try:
        async with engine.begin() as connection:
            counter = await _publish(connection, request)
    except RefusedError as refusal:
        return await _refuse(engine, request, str(refusal))
    except DBAPIError as error:
        # publish_changeset() refused (RAISE EXCEPTION), or the database did.
        return await _refuse(engine, request, _database_message(error))
    except Exception:
        logger.exception("publish request %s failed", request)
        await _refuse(engine, request, "The publisher failed. Nothing was published.")
        raise
    message = f"Published, publish #{counter}"
    logger.info("publish request %s published as #%s", request, counter)
    return Outcome(request, True, message, counter)


async def refuse_stale(engine: AsyncEngine, older_than: timedelta = STALE_AFTER) -> int:
    """Refuse requests a run claimed and never finished, so they don't block a
    new request for their changeset (one in flight at a time).

    It waits for the publish lock first: a publish still in progress holds it,
    and its own request is then finished by the time this looks.
    """
    requests = tables.publish_requests
    async with engine.begin() as connection:
        await connection.execute(select(func.pg_advisory_xact_lock(SYNC_LOCK_KEY)))
        result = await connection.execute(
            update(requests)
            .where(
                requests.c.status == "running",
                requests.c.started_at < func.now() - older_than,
            )
            .values(status="refused", finished_at=func.now(), outcome=STALE_OUTCOME)
        )
    if result.rowcount:
        logger.warning("refused %s stale publish request(s)", result.rowcount)
    return int(result.rowcount)


async def _claim(engine: AsyncEngine) -> UUID | None:
    requests = tables.publish_requests
    async with engine.begin() as connection:
        oldest = (
            select(requests.c.id)
            .where(requests.c.status == "pending")
            .order_by(requests.c.requested_at)
            .limit(1)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        claimed: UUID | None = (
            await connection.execute(
                update(requests)
                .where(requests.c.id == oldest)
                .values(status="running", started_at=func.now())
                .returning(requests.c.id)
            )
        ).scalar_one_or_none()
    return claimed


async def _publish(connection: AsyncConnection, request: UUID) -> int:
    # Held until commit: no sync and no other publish changes what is read
    # below before publish_changeset() (which takes it again) writes.
    await connection.execute(select(func.pg_advisory_xact_lock(SYNC_LOCK_KEY)))
    changeset = (
        await connection.execute(
            select(tables.publish_requests.c.changeset_id).where(
                tables.publish_requests.c.id == request
            )
        )
    ).scalar_one()
    looser_digest = (
        await connection.execute(
            select(tables.changesets.c.looser_digest).where(
                tables.changesets.c.id == changeset
            )
        )
    ).scalar_one()
    drafts = await changeset_drafts(connection, changeset)
    if not drafts:
        raise RefusedError("The changeset holds no recipes.")

    published = await read_published(connection)
    files = export_files(published)
    try:
        catalog = parse_catalog(files[CATALOG_FILE].encode())
        nutrition = parse_nutrition(
            files[NUTRIENTS_FILE].encode(), files[WEIGHTS_FILE].encode()
        )
    except (CatalogError, NutritionError) as error:
        raise RefusedError(f"The live catalog doesn't load: {error}") from error

    checked = check_changeset(
        drafts, published, catalog, nutrition, catalog.content_hash
    )
    if not checked.passed:
        raise RefusedError("The checks found problems. Run the checks in the admin.")
    if checked.looser_digest != looser_digest:
        # The reviewers ticked a different list of looser lines than the one
        # these checks find now (a catalog change, or newer code).
        raise RefusedError(
            "The food-rule changes differ from the ones reviewed. "
            "Run the checks again and confirm each looser line."
        )
    try:
        book = with_nutrition(book_with(drafts, published, catalog), nutrition)
    except (CanonicalError, RecipeError, NutritionError) as error:
        raise RefusedError(f"The whole book doesn't load: {error}") from error

    ids = {UUID(d.recipe_id) for d in drafts}
    rows = recipe_rows([r for r in book.recipes if r.id in ids], book.content)
    result = await connection.execute(
        text(
            "SELECT publish_changeset("
            ":request, :fingerprint, :looser_digest, CAST(:rows AS jsonb))"
        ),
        {
            "request": request,
            "fingerprint": fingerprint(drafts),
            "looser_digest": checked.looser_digest,
            "rows": json.dumps(rows, default=_json_value),
        },
    )
    return int(result.scalar_one())


async def changeset_drafts(connection: AsyncConnection, changeset: UUID) -> list[Draft]:
    versions, members = tables.recipe_versions, tables.changeset_versions
    base = versions.alias("base")
    rows = await connection.execute(
        select(
            versions.c.recipe_id,
            versions.c.version,
            versions.c.sha256,
            versions.c.document,
            base.c.sha256.label("base_sha256"),
            base.c.document.label("base_document"),
        )
        .join(
            members,
            and_(
                members.c.recipe_id == versions.c.recipe_id,
                members.c.version == versions.c.version,
            ),
        )
        .join(
            base,
            and_(
                base.c.recipe_id == versions.c.recipe_id,
                base.c.version == versions.c.based_on,
            ),
        )
        .where(members.c.changeset_id == changeset)
    )
    return [
        Draft(
            recipe_id=str(row.recipe_id),
            version=row.version,
            sha256=row.sha256,
            document=row.document,
            based_on_sha256=row.base_sha256,
            based_on_document=row.base_document,
        )
        for row in rows
    ]


async def _refuse(engine: AsyncEngine, request: UUID, message: str) -> Outcome:
    message = message[:MAX_OUTCOME]
    requests = tables.publish_requests
    async with engine.begin() as connection:
        await connection.execute(
            update(requests)
            .where(requests.c.id == request, requests.c.status == "running")
            .values(status="refused", finished_at=func.now(), outcome=message)
        )
    logger.info("publish request %s refused: %s", request, message)
    return Outcome(request, False, message)


def _database_message(error: DBAPIError) -> str:
    """The reason publish_changeset() gave, without the driver's wrapping."""
    original: Any = error.orig
    cause = getattr(original, "__cause__", None)
    message = getattr(cause, "message", None) or str(original).splitlines()[0]
    sqlstate = getattr(cause, "sqlstate", None)
    if sqlstate == "P0001":  # RAISE EXCEPTION in publish_changeset()
        return f"Refused: {message}."
    return "The database refused the publish. Nothing was published."


def _json_value(value: object) -> str:
    # UUIDs and the like; numbers, text, lists and booleans are JSON already.
    return str(value)
