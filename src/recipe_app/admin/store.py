"""What the admin reads from the authoring side (ADR-0028 rule 2).

Read only in phase 2. The published state (catalog, nutrition, recipe names)
is rebuilt from the published versions and kept until `publish_log` moves
on, so a page view costs one small query when nothing was published.
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, Uuid, and_, case, cast, func, or_, select
from sqlalchemy.dialects.postgresql import array as pg_array
from sqlalchemy.ext.asyncio import AsyncEngine

from recipe_app.domain.catalog import IngredientCatalog, parse_catalog
from recipe_app.domain.nutrition import NutritionTables, parse_nutrition
from recipe_app.infra import tables
from recipe_app.infra.authoring import read_published
from recipe_app.infra.documents import (
    CATALOG_FILE,
    NUTRIENTS_FILE,
    WEIGHTS_FILE,
    Documents,
    export_files,
)

# Admin pages list at most this many recipes at once.
MAX_PAGE = 100


@dataclass(frozen=True, slots=True)
class PublishedState:
    counter: int  # the publish_log row this state was built at; 0 = none yet
    at: datetime | None
    catalog: IngredientCatalog
    nutrition: NutritionTables
    names: Mapping[str, str]  # recipe id -> name
    ingredient_names: Mapping[str, str]
    # The published documents themselves, for the ingredient preview.
    documents: Documents


@dataclass(frozen=True, slots=True)
class RecipeRow:
    id: UUID
    name: str
    cuisine: str | None
    courses: Sequence[str]
    pairs_with: Sequence[str]
    version: int
    status: str
    published_at: datetime | None
    publisher: str | None
    photo: str | None


@dataclass(frozen=True, slots=True)
class VersionRow:
    version: int
    status: str
    sha256: str
    based_on: int | None
    author: str
    created_at: datetime
    publisher: str | None
    published_at: datetime | None


@dataclass(frozen=True, slots=True)
class LogRow:
    counter: int
    at: datetime
    actor: str
    recipe_count: int
    ingredient_count: int
    # Set when a changeset was published from the admin; None for a Git sync.
    changeset_id: UUID | None
    changeset_title: str | None
    # Up to LOG_SAMPLE of the recipes, as (recipe id, version published).
    sample: Sequence[tuple[UUID, int]]


# The publish log names this many recipes per publish; the rest are counted.
LOG_SAMPLE = 3


@dataclass(frozen=True, slots=True)
class AuditRow:
    id: int
    at: datetime
    actor: str
    action: str
    entity: str  # recipe, ingredient or changeset
    entity_id: str
    version: int | None
    before_sha256: str | None
    after_sha256: str | None
    detail: Mapping[str, Any]
    changeset_title: str | None  # for entity "changeset", or detail.changeset


@dataclass(frozen=True, slots=True)
class Totals:
    recipes: int
    drafts: int
    ingredients: int
    last_publish: datetime | None
    last_actor: str | None
    # Recipes publish from the admin (after the switch from Git).
    publishing_on: bool = False


class AdminStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self._state: PublishedState | None = None
        self._lock = asyncio.Lock()

    async def state(self) -> PublishedState:
        async with self.engine.connect() as connection:
            row = (
                await connection.execute(
                    select(tables.publish_log.c.counter, tables.publish_log.c.at)
                    .order_by(tables.publish_log.c.counter.desc())
                    .limit(1)
                )
            ).first()
        counter, at = (row.counter, row.at) if row else (0, None)
        if self._state is not None and self._state.counter == counter:
            return self._state
        async with self._lock:
            if self._state is None or self._state.counter != counter:
                self._state = await self._build(counter, at)
        return self._state

    async def _build(self, counter: int, at: datetime | None) -> PublishedState:
        async with self.engine.connect() as connection:
            await connection.execution_options(isolation_level="REPEATABLE READ")
            documents = await read_published(connection)
        files = export_files(documents)
        return PublishedState(
            counter=counter,
            at=at,
            catalog=parse_catalog(files[CATALOG_FILE].encode()),
            nutrition=parse_nutrition(
                files[NUTRIENTS_FILE].encode(), files[WEIGHTS_FILE].encode()
            ),
            names={r.id: str(r.document["name"]) for r in documents.recipes},
            ingredient_names={
                i.id: str(i.document["ingredient"]["name"])
                for i in documents.ingredients
            },
            documents=documents,
        )

    async def totals(self) -> Totals:
        heads, versions, log = (
            tables.recipe_heads,
            tables.recipe_versions,
            tables.publish_log,
        )
        async with self.engine.connect() as connection:
            recipes = await connection.scalar(select(func.count()).select_from(heads))
            drafts = await connection.scalar(
                select(func.count())
                .select_from(versions)
                .where(versions.c.status.in_(("draft", "in_review")))
            )
            ingredients = await connection.scalar(
                select(func.count()).select_from(tables.ingredient_heads)
            )
            last = (
                await connection.execute(
                    select(log.c.at, log.c.actor)
                    .order_by(log.c.counter.desc())
                    .limit(1)
                )
            ).first()
            source = await connection.scalar(
                select(tables.catalog_state.c.recipes_source)
            )
        return Totals(
            recipes or 0,
            drafts or 0,
            ingredients or 0,
            last.at if last else None,
            last.actor if last else None,
            publishing_on=source == "database",
        )

    async def recipes(
        self,
        *,
        query: str = "",
        cuisine: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[RecipeRow], int]:
        """Published recipes by name, with the total that match."""
        heads, versions = tables.recipe_heads, tables.recipe_versions
        document = versions.c.document
        name = document["name"].astext
        conditions = []
        for word in query.split():
            # Every word typed must appear in the name or in one of the
            # also-known-as names (matched per name, not as JSON text).
            pattern = f"%{_escape_like(word)}%"
            other_names = func.jsonb_array_elements_text(
                document["also_known_as"]
            ).table_valued("value")
            conditions.append(
                or_(
                    name.ilike(pattern, escape="\\"),
                    select(other_names.c.value)
                    .where(other_names.c.value.ilike(pattern, escape="\\"))
                    .exists(),
                )
            )
        if cuisine:
            conditions.append(document["cuisine"].astext == cuisine)
        joined = heads.join(
            versions,
            and_(
                versions.c.recipe_id == heads.c.id,
                versions.c.version == heads.c.published_version,
            ),
        )
        async with self.engine.connect() as connection:
            total = await connection.scalar(
                select(func.count()).select_from(joined).where(*conditions)
            )
            rows = await connection.execute(
                select(
                    heads.c.id,
                    heads.c.status.label("head_status"),
                    versions.c.version,
                    versions.c.document,
                    versions.c.published_at,
                    versions.c.publisher,
                )
                .select_from(joined)
                .where(*conditions)
                .order_by(name, heads.c.id)
                .limit(min(max(limit, 1), MAX_PAGE))
                .offset(max(offset, 0))
            )
            result = [
                RecipeRow(
                    id=row.id,
                    name=str(row.document["name"]),
                    cuisine=row.document.get("cuisine"),
                    courses=list(row.document.get("courses", [])),
                    pairs_with=list(row.document.get("pairs_with", [])),
                    version=row.version,
                    status=row.head_status,
                    published_at=row.published_at,
                    publisher=row.publisher,
                    photo=(row.document.get("image") or {}).get("version"),
                )
                for row in rows
            ]
        return result, total or 0

    async def versions(self, recipe_id: UUID) -> list[VersionRow]:
        versions = tables.recipe_versions
        async with self.engine.connect() as connection:
            rows = await connection.execute(
                select(
                    versions.c.version,
                    versions.c.status,
                    versions.c.sha256,
                    versions.c.based_on,
                    versions.c.author,
                    versions.c.created_at,
                    versions.c.publisher,
                    versions.c.published_at,
                )
                .where(versions.c.recipe_id == recipe_id)
                .order_by(versions.c.version.desc())
            )
            return [VersionRow(**row._mapping) for row in rows]

    async def head(self, recipe_id: UUID) -> Mapping[str, Any] | None:
        heads = tables.recipe_heads
        async with self.engine.connect() as connection:
            row = (
                await connection.execute(select(heads).where(heads.c.id == recipe_id))
            ).first()
        return dict(row._mapping) if row else None

    async def document(self, recipe_id: UUID, version: int) -> Mapping[str, Any] | None:
        versions = tables.recipe_versions
        async with self.engine.connect() as connection:
            return await connection.scalar(
                select(versions.c.document).where(
                    versions.c.recipe_id == recipe_id, versions.c.version == version
                )
            )

    async def audit_log(
        self,
        *,
        limit: int,
        before: int | None = None,
        actor: str | None = None,
        actions: Sequence[str] | None = None,
        entity: str | None = None,
        entity_ids: Sequence[str] | None = None,
        since: datetime | None = None,
    ) -> list[AuditRow]:
        """The audit log, newest first, a page at a time (ADR-0028 rule 6).

        Read only: the admin login may add to the log and read it, and the
        append-only trigger refuses every update or delete, whoever asks.
        `entity_ids` narrows to those recipes, ingredients or changesets (an
        empty list finds nothing)."""
        audit, sets = tables.audit_log, tables.changesets
        # The changeset a line belongs to: itself, or the one in its detail.
        changeset = case(
            (audit.c.entity == "changeset", audit.c.entity_id),
            else_=audit.c.detail["changeset"].astext,
        )
        query = (
            select(audit, sets.c.title.label("changeset_title"))
            .outerjoin(sets, cast(sets.c.id, Text) == changeset)
            .order_by(audit.c.id.desc())
            .limit(limit)
        )
        if entity_ids is not None and not entity_ids:
            return []
        if before is not None:
            query = query.where(audit.c.id < before)
        if actor:
            query = query.where(audit.c.actor == actor)
        if actions:
            query = query.where(audit.c.action.in_(list(actions)))
        if entity:
            query = query.where(audit.c.entity == entity)
        if entity_ids is not None:
            query = query.where(audit.c.entity_id.in_(list(entity_ids)))
        if since is not None:
            query = query.where(audit.c.at >= since)
        async with self.engine.connect() as connection:
            rows = (await connection.execute(query)).all()
        return [
            AuditRow(
                id=row.id,
                at=row.at,
                actor=row.actor,
                action=row.action,
                entity=row.entity,
                entity_id=row.entity_id,
                version=row.version,
                before_sha256=row.before_sha256,
                after_sha256=row.after_sha256,
                detail=dict(row.detail or {}),
                changeset_title=row.changeset_title,
            )
            for row in rows
        ]

    async def changesets_titled(self, needle: str, limit: int) -> list[str]:
        """Ids of changesets whose title contains `needle`, any case."""
        sets = tables.changesets
        async with self.engine.connect() as connection:
            found = await connection.scalars(
                select(sets.c.id)
                .where(sets.c.title.icontains(needle, autoescape=True))
                .order_by(sets.c.created_at.desc())
                .limit(limit)
            )
            return [str(item) for item in found]

    async def audit_actors(self) -> list[str]:
        """Everyone who appears in the audit log, for the Person filter."""
        audit = tables.audit_log
        async with self.engine.connect() as connection:
            return list(
                (
                    await connection.scalars(
                        select(audit.c.actor).distinct().order_by(audit.c.actor)
                    )
                ).all()
            )

    async def publish_log(
        self,
        *,
        limit: int,
        before: int | None = None,
        recipes: Sequence[UUID] | None = None,
        source: str | None = None,
    ) -> list[LogRow]:
        """Every publish, newest first (ADR-0028 rule 4), a page at a time;
        only those touching one of `recipes`, and only from changesets
        (source "changeset") or from Git (source "git"), when given."""
        log, requests, sets, versions = (
            tables.publish_log,
            tables.publish_requests,
            tables.changesets,
            tables.recipe_versions,
        )
        query = (
            select(
                log.c.counter,
                log.c.at,
                log.c.actor,
                log.c.recipe_ids,
                func.cardinality(log.c.recipe_ids).label("recipe_count"),
                func.cardinality(log.c.ingredient_ids).label("ingredient_count"),
                sets.c.id.label("changeset_id"),
                sets.c.title.label("changeset_title"),
            )
            .outerjoin(requests, requests.c.publish_counter == log.c.counter)
            .outerjoin(sets, sets.c.id == requests.c.changeset_id)
            .order_by(log.c.counter.desc())
            .limit(limit)
        )
        if before is not None:
            query = query.where(log.c.counter < before)
        if recipes is not None and not recipes:
            return []
        if recipes is not None:
            query = query.where(
                log.c.recipe_ids.op("&&")(pg_array(list(recipes), type_=Uuid))
            )
        if source == "changeset":
            query = query.where(sets.c.id.is_not(None))
        elif source == "git":
            query = query.where(sets.c.id.is_(None))
        async with self.engine.connect() as connection:
            rows = (await connection.execute(query)).all()
            wanted = [
                (recipe, row.at)
                for row in rows
                for recipe in list(row.recipe_ids)[:LOG_SAMPLE]
            ]
            published: dict[tuple[UUID, datetime], int] = {}
            if wanted:
                for found in await connection.execute(
                    select(
                        versions.c.recipe_id,
                        versions.c.published_at,
                        versions.c.version,
                    ).where(
                        func.row(versions.c.recipe_id, versions.c.published_at).in_(
                            wanted
                        )
                    )
                ):
                    published[(found.recipe_id, found.published_at)] = found.version
        return [
            LogRow(
                counter=row.counter,
                at=row.at,
                actor=row.actor,
                recipe_count=row.recipe_count or 0,
                ingredient_count=row.ingredient_count or 0,
                changeset_id=row.changeset_id,
                changeset_title=row.changeset_title,
                sample=[
                    (recipe, published[(recipe, row.at)])
                    for recipe in list(row.recipe_ids)[:LOG_SAMPLE]
                    if (recipe, row.at) in published
                ],
            )
            for row in rows
        ]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
