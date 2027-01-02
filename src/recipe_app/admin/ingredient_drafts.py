"""Ingredient drafts and their place in a changeset (ADR-0028 phase 3b).

The same rules as recipe drafts (editing.py): a draft is a copy of the
published version as the next version, one unpublished edit per ingredient,
edited only while it is a draft, and it joins an open changeset. A changeset
may hold recipe and ingredient drafts together; Editing checks, submits,
withdraws and asks to publish the whole changeset.

Only people edit the catalog: the photo token (Role.PHOTOS) can't, because
one flag on one ingredient changes the answer for every recipe that uses it.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from recipe_app.admin.access import Person
from recipe_app.admin.checks import IngredientDraft
from recipe_app.admin.edit_common import WRITERS, EditError, audit, need, now, touch
from recipe_app.infra import tables
from recipe_app.infra.documents import digest

if TYPE_CHECKING:
    from recipe_app.admin.editing import Editing

# The schema version of an ingredient document ({"ingredient", "nutrients",
# "weights"}), as `db sync` records it.
INGREDIENT_SCHEMA = 1
# An ingredient document is well under 2 KB.
MAX_INGREDIENT_BYTES = 16 * 1024
DOCUMENT_KEYS = frozenset({"ingredient", "nutrients", "weights"})


@dataclass(frozen=True, slots=True)
class IngredientDraftRow:
    ingredient_id: str
    version: int
    based_on: int
    status: str
    author: str
    created_at: datetime
    document: Mapping[str, Any]
    changeset_id: Any
    published_version: int


def validate_shape(ingredient_id: str, document: Mapping[str, Any]) -> None:
    """What a draft must look like to be saved at all. Everything else (the
    fields, the nutrients, the search terms) is the checks' job, so a draft
    may be unfinished while it is written."""

    if not isinstance(document, Mapping) or not isinstance(
        document.get("ingredient"), Mapping
    ):
        raise EditError(422, "An ingredient must be an object with an ingredient.")
    if set(document) - DOCUMENT_KEYS:
        raise EditError(
            422, f"An ingredient holds only {', '.join(sorted(DOCUMENT_KEYS))}."
        )
    if document["ingredient"].get("id") != ingredient_id:
        raise EditError(422, "A draft can't change the ingredient's id.")
    for key in ("nutrients", "weights"):
        rows = document.get(key, [])
        if not isinstance(rows, list) or not all(isinstance(r, Mapping) for r in rows):
            raise EditError(422, f"{key} must be a list of objects.")
    # Each entry belongs to this ingredient, as the data files say: nutrients
    # are its own or a variant of it (`variant_of`); a weight is for it or
    # for one of those variants.
    variants = set()
    for row in document.get("nutrients", []):
        if row.get("variant_of", row.get("id")) != ingredient_id:
            raise EditError(
                422, f"nutrients {row.get('id')!r} belong to another ingredient."
            )
        variants.add(row.get("id"))
    for row in document.get("weights", []):
        if row.get("id") not in variants | {ingredient_id}:
            raise EditError(
                422, f"weight {row.get('id')!r} belongs to another ingredient."
            )
    size = len(json.dumps(document, ensure_ascii=False).encode("utf-8"))
    if size > MAX_INGREDIENT_BYTES:
        raise EditError(413, "This ingredient is too large to save.")


class IngredientDrafts:
    def __init__(self, editing: "Editing") -> None:
        self.editing = editing

    async def start(self, person: Person, ingredient_id: str) -> int:

        need(person, WRITERS, "edit ingredients")
        versions, heads = tables.ingredient_versions, tables.ingredient_heads
        async with self.editing._write() as connection:
            await connection.execute(
                select(
                    func.pg_advisory_xact_lock(
                        func.hashtextextended(f"ingredient:{ingredient_id}", 0)
                    )
                )
            )
            head = (
                await connection.execute(
                    select(heads.c.published_version).where(heads.c.id == ingredient_id)
                )
            ).first()
            if head is None:
                raise EditError(404, "There is no such ingredient.")
            pending = await connection.scalar(
                select(versions.c.version).where(
                    versions.c.ingredient_id == ingredient_id,
                    versions.c.status.in_(("draft", "in_review")),
                )
            )
            if pending is not None:
                raise EditError(
                    409, f"This ingredient already has an unpublished v{pending}."
                )
            latest = await connection.scalar(
                select(func.max(versions.c.version)).where(
                    versions.c.ingredient_id == ingredient_id
                )
            )
            document = await connection.scalar(
                select(versions.c.document).where(
                    versions.c.ingredient_id == ingredient_id,
                    versions.c.version == head.published_version,
                )
            )
            if document is None:
                raise EditError(409, "The published version is missing.")
            version = int(latest) + 1
            try:
                async with connection.begin_nested():
                    await connection.execute(
                        insert(versions).values(
                            ingredient_id=ingredient_id,
                            version=version,
                            document=document,
                            schema_version=INGREDIENT_SCHEMA,
                            sha256=digest(document),
                            status="draft",
                            based_on=head.published_version,
                            author=person.email,
                            created_at=now(),
                        )
                    )
            except IntegrityError as error:
                raise EditError(
                    409, "Someone else just started a draft of this ingredient."
                ) from error
            await audit(
                connection, person, "start draft", "ingredient", ingredient_id, version
            )
        return version

    async def save(
        self,
        person: Person,
        ingredient_id: str,
        version: int,
        document: Mapping[str, Any],
    ) -> str:

        need(person, WRITERS, "edit ingredients")
        validate_shape(ingredient_id, document)
        versions = tables.ingredient_versions
        sha = digest(document)
        async with self.editing._write() as connection:
            row = await _lock_draft(connection, ingredient_id, version)
            if row.sha256 == sha:
                return sha
            await connection.execute(
                update(versions)
                .where(
                    versions.c.ingredient_id == ingredient_id,
                    versions.c.version == version,
                )
                .values(document=dict(document), sha256=sha)
            )
            await audit(
                connection,
                person,
                "save draft",
                "ingredient",
                ingredient_id,
                version,
                before=row.sha256,
                after=sha,
            )
            await _touch_changeset_of(connection, ingredient_id, version)
        return sha

    async def discard(self, person: Person, ingredient_id: str, version: int) -> None:

        need(person, WRITERS, "edit ingredients")
        versions = tables.ingredient_versions
        async with self.editing._write() as connection:
            row = await _lock_draft(connection, ingredient_id, version)
            await _touch_changeset_of(connection, ingredient_id, version)
            await connection.execute(
                versions.delete().where(
                    versions.c.ingredient_id == ingredient_id,
                    versions.c.version == version,
                )
            )
            await audit(
                connection,
                person,
                "discard draft",
                "ingredient",
                ingredient_id,
                version,
                before=row.sha256,
            )

    async def draft_of(self, ingredient_id: str) -> IngredientDraftRow | None:
        async with self.editing.engine.connect() as connection:
            rows = await _draft_rows(
                connection,
                tables.ingredient_versions.c.ingredient_id == ingredient_id,
                tables.ingredient_versions.c.status.in_(("draft", "in_review")),
                outer=True,
            )
        return rows[0] if rows else None

    async def add(self, person: Person, changeset: Any, ingredient_id: str) -> None:

        need(person, WRITERS, "add an ingredient to a changeset")
        versions = tables.ingredient_versions
        members = tables.changeset_ingredient_versions
        async with self.editing._write() as connection:
            await self.editing._lock_changeset(connection, changeset, "open")
            draft = (
                await connection.execute(
                    select(versions.c.version)
                    .where(
                        versions.c.ingredient_id == ingredient_id,
                        versions.c.status == "draft",
                    )
                    .with_for_update()
                )
            ).first()
            if draft is None:
                raise EditError(409, "Start a draft of this ingredient first.")
            elsewhere = await connection.scalar(
                select(members.c.changeset_id).where(
                    members.c.ingredient_id == ingredient_id,
                    members.c.version == draft.version,
                )
            )
            if elsewhere == changeset:
                return
            if elsewhere is not None:
                raise EditError(409, "This draft is already in another changeset.")
            await connection.execute(
                insert(members).values(
                    changeset_id=changeset,
                    ingredient_id=ingredient_id,
                    version=draft.version,
                )
            )
            await touch(connection, changeset)
            await audit(
                connection,
                person,
                "add ingredient",
                "changeset",
                changeset,
                None,
                {"ingredient_id": ingredient_id, "version": draft.version},
            )

    async def remove(self, person: Person, changeset: Any, ingredient_id: str) -> None:

        need(person, WRITERS, "change a changeset")
        members = tables.changeset_ingredient_versions
        async with self.editing._write() as connection:
            await self.editing._lock_changeset(connection, changeset, "open")
            removed = await connection.execute(
                members.delete().where(
                    members.c.changeset_id == changeset,
                    members.c.ingredient_id == ingredient_id,
                )
            )
            if removed.rowcount == 0:
                raise EditError(404, "That ingredient isn't in this changeset.")
            await touch(connection, changeset)
            await audit(
                connection,
                person,
                "remove ingredient",
                "changeset",
                changeset,
                None,
                {"ingredient_id": ingredient_id},
            )


# ---------------------------------------------------------------------------
# What Editing uses for a whole changeset


def held(changeset: Any) -> Any:
    members = tables.changeset_ingredient_versions
    return select(members.c.ingredient_id, members.c.version).where(
        members.c.changeset_id == changeset
    )


async def members_to_check(
    connection: AsyncConnection, changeset: Any
) -> list[IngredientDraft]:
    versions = tables.ingredient_versions
    members = tables.changeset_ingredient_versions
    base = versions.alias("base")
    rows = await connection.execute(
        select(
            versions.c.ingredient_id,
            versions.c.version,
            versions.c.sha256,
            versions.c.document,
            base.c.sha256.label("base_sha256"),
            base.c.document.label("base_document"),
        )
        .join(
            members,
            and_(
                members.c.ingredient_id == versions.c.ingredient_id,
                members.c.version == versions.c.version,
            ),
        )
        .join(
            base,
            and_(
                base.c.ingredient_id == versions.c.ingredient_id,
                base.c.version == versions.c.based_on,
            ),
        )
        .where(members.c.changeset_id == changeset)
    )
    return [
        IngredientDraft(
            ingredient_id=row.ingredient_id,
            version=row.version,
            sha256=row.sha256,
            document=row.document,
            based_on_sha256=row.base_sha256,
            based_on_document=row.base_document,
        )
        for row in rows
    ]


async def member_rows(
    connection: AsyncConnection, changeset: Any
) -> list[IngredientDraftRow]:
    return await _draft_rows(
        connection,
        tables.changeset_ingredient_versions.c.changeset_id == changeset,
        outer=False,
    )


async def out_of_date(connection: AsyncConnection, changeset: Any) -> list[str]:
    """Names of the changeset's ingredients published again since their
    draft started."""
    versions, heads = tables.ingredient_versions, tables.ingredient_heads
    members = tables.changeset_ingredient_versions
    name = versions.c.document["ingredient"]["name"].astext
    return list(
        (
            await connection.scalars(
                select(name)
                .join(
                    members,
                    and_(
                        members.c.ingredient_id == versions.c.ingredient_id,
                        members.c.version == versions.c.version,
                    ),
                )
                .join(heads, heads.c.id == versions.c.ingredient_id)
                .where(
                    members.c.changeset_id == changeset,
                    versions.c.based_on != heads.c.published_version,
                )
                .order_by(name)
            )
        ).all()
    )


async def authors(connection: AsyncConnection, changeset: Any) -> set[str]:
    """Everyone who wrote one of the changeset's ingredient versions: its
    author and whoever started or saved it. publish_changeset() counts the
    same people."""
    versions, audit = tables.ingredient_versions, tables.audit_log
    members = tables.changeset_ingredient_versions
    found = set(
        (
            await connection.scalars(
                select(versions.c.author).join(
                    members,
                    and_(
                        members.c.ingredient_id == versions.c.ingredient_id,
                        members.c.version == versions.c.version,
                        members.c.changeset_id == changeset,
                    ),
                )
            )
        ).all()
    )
    found |= set(
        (
            await connection.scalars(
                select(audit.c.actor)
                .distinct()
                .where(
                    audit.c.entity == "ingredient",
                    audit.c.action.in_(("start draft", "save draft")),
                    func.row(audit.c.entity_id, audit.c.version).in_(held(changeset)),
                )
            )
        ).all()
    )
    return found


async def _lock_draft(
    connection: AsyncConnection, ingredient_id: str, version: int
) -> Any:

    versions = tables.ingredient_versions
    row = (
        await connection.execute(
            select(versions.c.status, versions.c.sha256, versions.c.author)
            .where(
                versions.c.ingredient_id == ingredient_id,
                versions.c.version == version,
            )
            .with_for_update()
        )
    ).first()
    if row is None:
        raise EditError(404, "There is no such draft.")
    if row.status != "draft":
        raise EditError(
            409, f"v{version} is {row.status.replace('_', ' ')} and can't be edited."
        )
    return row


async def _touch_changeset_of(
    connection: AsyncConnection, ingredient_id: str, version: int
) -> None:

    members = tables.changeset_ingredient_versions
    changeset = await connection.scalar(
        select(members.c.changeset_id).where(
            members.c.ingredient_id == ingredient_id, members.c.version == version
        )
    )
    if changeset is not None:
        await touch(connection, changeset)


async def _draft_rows(
    connection: AsyncConnection, *where: Any, outer: bool
) -> list[IngredientDraftRow]:
    versions, heads = tables.ingredient_versions, tables.ingredient_heads
    members = tables.changeset_ingredient_versions
    on = and_(
        members.c.ingredient_id == versions.c.ingredient_id,
        members.c.version == versions.c.version,
    )
    statement = select(
        versions.c.ingredient_id,
        versions.c.version,
        versions.c.based_on,
        versions.c.status,
        versions.c.author,
        versions.c.created_at,
        versions.c.document,
        members.c.changeset_id,
        heads.c.published_version,
    )
    statement = (
        statement.outerjoin(members, on) if outer else statement.join(members, on)
    )
    rows = await connection.execute(
        statement.join(heads, heads.c.id == versions.c.ingredient_id)
        .where(*where)
        .order_by(versions.c.document["ingredient"]["name"].astext)
    )
    return [IngredientDraftRow(**row._mapping) for row in rows]


def ids(drafts: Sequence[IngredientDraft]) -> list[str]:
    return sorted(d.ingredient_id for d in drafts)
