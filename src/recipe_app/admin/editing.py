"""What the admin writes: drafts, changesets and reviewer ticks (ADR-0028 rule 3).

Everything up to review, and a request to publish. Nothing here publishes:
only the publisher job can (migration eacd26aef1fc), and the database refuses
anything else. The login is
read-only by default, so each write opens its own read-write transaction and
a bug in a read path still can't write.

Every action leaves an audit row with the person's email from the Access
token.
"""

import asyncio
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, and_, cast, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from recipe_app.admin import ingredient_drafts
from recipe_app.admin.access import SERVICE_ID, Person, Role
from recipe_app.admin.carry import Carried, carry
from recipe_app.admin.checks import Draft, check_changeset, checked_hash
from recipe_app.admin.edit_common import (
    EDITORS,
    PUBLISHERS,
    REVIEWERS,
    WRITERS,
    EditError,
    need,
)
from recipe_app.admin.edit_common import audit as _audit
from recipe_app.admin.edit_common import now as _now
from recipe_app.admin.edit_common import touch as _changed
from recipe_app.admin.store import AdminStore
from recipe_app.domain.image import parse_image
from recipe_app.infra import tables
from recipe_app.infra.authoring import read_published
from recipe_app.infra.database import READ_WRITE
from recipe_app.infra.documents import RECIPE_SCHEMA, digest

# A recipe document is a few KB; this is far above any real one.
MAX_DOCUMENT_BYTES = 64 * 1024
MAX_REASON = 500


@dataclass(frozen=True, slots=True)
class DraftRow:
    recipe_id: UUID
    version: int
    based_on: int
    status: str
    author: str
    created_at: datetime
    document: Mapping[str, Any]
    changeset_id: UUID | None
    # The version the app shows now: a draft based on an older one is out of
    # date and must be carried onto it (carry_draft) before it is submitted.
    published_version: int
    # When this version came from carrying an older draft: where each side's
    # edits landed (admin.carry), so the editor can show what both changed.
    carried: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ChangesetRow:
    id: UUID
    title: str
    status: str
    author: str
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    report: Mapping[str, Any] | None
    checked_at: datetime | None
    checked_hash: str | None
    looser_digest: str | None
    recipe_count: int
    ingredient_count: int = 0


@dataclass(frozen=True, slots=True)
class Tick:
    line: str
    actor: str
    at: datetime
    reason: str


@dataclass(frozen=True, slots=True)
class PublishRequestRow:
    id: UUID
    requested_by: str
    requested_at: datetime
    reason: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    outcome: str | None
    publish_counter: int | None


@dataclass(frozen=True, slots=True)
class ChangesetDetail:
    changeset: ChangesetRow
    drafts: Sequence[DraftRow]
    # Ticks given against the current looser digest; older ones no longer count.
    ticks: Sequence[Tick]
    # The stored report checked exactly what the changeset holds now.
    report_current: bool
    # Every publish request, oldest first: the "What happened" timeline.
    requests: Sequence[PublishRequestRow] = ()
    # False until the flip: recipes still come from Git (ADR-0028 phase 3a).
    publishing_on: bool = False
    # The changeset's ingredient drafts (phase 3b).
    ingredients: Sequence[ingredient_drafts.IngredientDraftRow] = ()
    # False until the catalog flip: the catalog still comes from Git.
    ingredient_publishing_on: bool = False


class Editing:
    def __init__(self, store: AdminStore) -> None:
        self.store = store
        self.ingredients = ingredient_drafts.IngredientDrafts(self)

    @property
    def engine(self) -> AsyncEngine:
        return self.store.engine

    def _write(self) -> "_WriteTransaction":
        """A read-write transaction on a login that is read-only by default."""
        return _WriteTransaction(self.engine)

    # ------------------------------------------------------------------ drafts

    async def start_draft(self, person: Person, recipe_id: UUID) -> int:
        """A new draft: a copy of the published version, as the next version."""
        need(person, EDITORS, "edit recipes")
        versions, heads = tables.recipe_versions, tables.recipe_heads
        async with self._write() as connection:
            # One start at a time per recipe: two concurrent starts would both
            # pass the pending check and pick the same next version. A
            # transaction-level advisory lock needs no grant and ends with
            # the transaction.
            await connection.execute(
                select(
                    func.pg_advisory_xact_lock(func.hashtextextended(str(recipe_id), 0))
                )
            )
            head = (
                await connection.execute(
                    select(heads.c.published_version, heads.c.status).where(
                        heads.c.id == recipe_id
                    )
                )
            ).first()
            if head is None:
                raise EditError(404, "There is no such recipe.")
            if head.status != "live":
                raise EditError(409, "This recipe is retired.")
            pending = await connection.scalar(
                select(versions.c.version).where(
                    versions.c.recipe_id == recipe_id,
                    versions.c.status.in_(("draft", "in_review")),
                )
            )
            if pending is not None:
                raise EditError(
                    409, f"This recipe already has an unpublished v{pending}."
                )
            latest = await connection.scalar(
                select(func.max(versions.c.version)).where(
                    versions.c.recipe_id == recipe_id
                )
            )
            document = await connection.scalar(
                select(versions.c.document).where(
                    versions.c.recipe_id == recipe_id,
                    versions.c.version == head.published_version,
                )
            )
            if document is None:
                raise EditError(409, "The published version is missing.")
            version = int(latest) + 1
            now = _now()
            await _insert_draft(
                connection,
                insert(versions).values(
                    recipe_id=recipe_id,
                    version=version,
                    document=document,
                    schema_version=RECIPE_SCHEMA,
                    sha256=digest(document),
                    status="draft",
                    based_on=head.published_version,
                    author=person.email,
                    created_at=now,
                ),
            )
            await _audit(
                connection, person, "start draft", "recipe", recipe_id, version
            )
        return version

    async def save_draft(
        self, person: Person, recipe_id: UUID, version: int, document: Mapping[str, Any]
    ) -> str:
        """Replace a draft's document. A draft may be invalid while it is being
        written; the checks say so, and submit refuses it."""
        need(person, EDITORS, "edit recipes")
        _validate_shape(recipe_id, document)
        versions = tables.recipe_versions
        sha = digest(document)
        async with self._write() as connection:
            row = await self._lock_draft(connection, recipe_id, version)
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, row.author, "draft")
                await _refuse_unless_image(connection, recipe_id, version, document)
            if row.sha256 == sha:
                return sha
            await connection.execute(
                update(versions)
                .where(versions.c.recipe_id == recipe_id, versions.c.version == version)
                .values(document=dict(document), sha256=sha)
            )
            await _audit(
                connection,
                person,
                "save draft",
                "recipe",
                recipe_id,
                version,
                before=row.sha256,
                after=sha,
            )
            await _touch_changeset_of(connection, recipe_id, version)
        return sha

    async def discard_draft(
        self, person: Person, recipe_id: UUID, version: int
    ) -> None:
        need(person, EDITORS, "edit recipes")
        versions = tables.recipe_versions
        async with self._write() as connection:
            row = await self._lock_draft(connection, recipe_id, version)
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, row.author, "draft")
            await _touch_changeset_of(connection, recipe_id, version)
            await connection.execute(
                versions.delete().where(
                    versions.c.recipe_id == recipe_id, versions.c.version == version
                )
            )
            await _audit(
                connection,
                person,
                "discard draft",
                "recipe",
                recipe_id,
                version,
                before=row.sha256,
            )

    async def carry_draft(
        self, person: Person, recipe_id: UUID, version: int
    ) -> tuple[int, Carried]:
        """Carry an out-of-date draft onto the version published now.

        The draft becomes the next version, based on the published one, with
        the draft's edits merged onto it (admin.carry), in the same
        changeset. Whoever wrote the old draft still counts as its author:
        the carry's audit row names them, and the publisher counts them too.
        A carry merges other people's work, so it is for people who write.
        """
        need(person, WRITERS, "carry a draft")
        versions, heads, members = (
            tables.recipe_versions,
            tables.recipe_heads,
            tables.changeset_versions,
        )
        async with self._write() as connection:
            await connection.execute(
                select(
                    func.pg_advisory_xact_lock(func.hashtextextended(str(recipe_id), 0))
                )
            )
            await self._lock_draft(connection, recipe_id, version)
            old = (
                await connection.execute(
                    select(
                        versions.c.document,
                        versions.c.based_on,
                        versions.c.author,
                        versions.c.sha256,
                    ).where(
                        versions.c.recipe_id == recipe_id,
                        versions.c.version == version,
                    )
                )
            ).one()
            head = (
                await connection.execute(
                    select(heads.c.published_version, heads.c.status).where(
                        heads.c.id == recipe_id
                    )
                )
            ).one()
            if head.status != "live":
                raise EditError(409, "This recipe is retired.")
            if old.based_on == head.published_version:
                raise EditError(409, "This draft is already up to date.")
            documents = dict(
                (
                    await connection.execute(
                        select(versions.c.version, versions.c.document).where(
                            versions.c.recipe_id == recipe_id,
                            versions.c.version.in_(
                                (old.based_on, head.published_version)
                            ),
                        )
                    )
                ).all()
            )
            if len(documents) != 2:
                raise EditError(409, "A published version is missing.")
            carried = carry(
                documents[old.based_on],
                old.document,
                documents[head.published_version],
            )
            authors = sorted(
                await _version_authors(connection, recipe_id, version, old.author)
            )
            changeset = await connection.scalar(
                select(members.c.changeset_id).where(
                    members.c.recipe_id == recipe_id, members.c.version == version
                )
            )
            if changeset is not None:
                await self._lock_changeset(connection, changeset, "open")
                await connection.execute(
                    members.delete().where(
                        members.c.recipe_id == recipe_id, members.c.version == version
                    )
                )
            await connection.execute(
                versions.delete().where(
                    versions.c.recipe_id == recipe_id, versions.c.version == version
                )
            )
            latest = await connection.scalar(
                select(func.max(versions.c.version)).where(
                    versions.c.recipe_id == recipe_id
                )
            )
            new = int(latest) + 1
            sha = digest(carried.document)
            await _insert_draft(
                connection,
                insert(versions).values(
                    recipe_id=recipe_id,
                    version=new,
                    document=carried.document,
                    schema_version=RECIPE_SCHEMA,
                    sha256=sha,
                    status="draft",
                    based_on=head.published_version,
                    author=old.author,
                    created_at=_now(),
                ),
            )
            if changeset is not None:
                await connection.execute(
                    insert(members).values(
                        changeset_id=changeset, recipe_id=recipe_id, version=new
                    )
                )
                await _changed(connection, changeset)
            await _audit(
                connection,
                person,
                "carry draft",
                "recipe",
                recipe_id,
                new,
                {
                    "from_version": version,
                    "from_based_on": old.based_on,
                    "onto": head.published_version,
                    "authors": authors,
                    "mine": carried.mine,
                    "theirs": carried.theirs,
                    "both": carried.both,
                    "conflicts": carried.conflicts,
                },
                before=old.sha256,
                after=sha,
            )
        return new, carried

    async def draft_of(self, recipe_id: UUID) -> DraftRow | None:
        """The recipe's unpublished version, if it has one."""
        versions, members = tables.recipe_versions, tables.changeset_versions
        async with self.engine.connect() as connection:
            row = (
                await connection.execute(
                    select(
                        versions.c.recipe_id,
                        versions.c.version,
                        versions.c.based_on,
                        versions.c.status,
                        versions.c.author,
                        versions.c.created_at,
                        versions.c.document,
                        members.c.changeset_id,
                        tables.recipe_heads.c.published_version,
                    )
                    .outerjoin(
                        members,
                        and_(
                            members.c.recipe_id == versions.c.recipe_id,
                            members.c.version == versions.c.version,
                        ),
                    )
                    .join(
                        tables.recipe_heads,
                        tables.recipe_heads.c.id == versions.c.recipe_id,
                    )
                    .where(
                        versions.c.recipe_id == recipe_id,
                        versions.c.status.in_(("draft", "in_review")),
                    )
                )
            ).first()
        if row is None:
            return None
        return DraftRow(
            **row._mapping, carried=await self._carried(row.recipe_id, row.version)
        )

    async def _carried(self, recipe_id: UUID, version: int) -> dict[str, Any] | None:
        async with self.engine.connect() as connection:
            found = await _last_carry(connection, recipe_id, version)
        if found is None:
            return None
        detail, checked = found
        return {
            **{
                key: detail.get(key)
                for key in ("from_version", "onto", "mine", "theirs", "both")
            },
            "conflicts": detail.get("conflicts") or [],
            "checked": checked,
        }

    async def check_carry(self, person: Person, recipe_id: UUID, version: int) -> None:
        """Record that a person looked at every conflict a carry left (the
        draft's value kept, the published one shown beside it). Only a person
        can say that: never a service token, whatever its role."""
        need(person, WRITERS, "look at a carry's conflicts")
        if SERVICE_ID.fullmatch(person.email):
            raise EditError(403, "Only a person can confirm a carry's conflicts.")
        async with self._write() as connection:
            await self._lock_draft(connection, recipe_id, version)
            found = await _last_carry(connection, recipe_id, version)
            if found is None or not found[0].get("both"):
                raise EditError(409, "This draft has no conflicts to look at.")
            if found[1]:
                return
            await _audit(
                connection, person, "check carry", "recipe", recipe_id, version
            )

    async def preview_carry(self, recipe_id: UUID, version: int) -> Carried:
        """What carry_draft would do, without doing it."""
        versions, heads = tables.recipe_versions, tables.recipe_heads
        async with self.engine.connect() as connection:
            draft = (
                await connection.execute(
                    select(
                        versions.c.document,
                        versions.c.based_on,
                        versions.c.status,
                        heads.c.published_version,
                    )
                    .join(heads, heads.c.id == versions.c.recipe_id)
                    .where(
                        versions.c.recipe_id == recipe_id,
                        versions.c.version == version,
                    )
                )
            ).first()
            if draft is None or draft.status != "draft":
                raise EditError(404, "There is no such draft.")
            if draft.based_on == draft.published_version:
                raise EditError(409, "This draft is already up to date.")
            documents = dict(
                (
                    await connection.execute(
                        select(versions.c.version, versions.c.document).where(
                            versions.c.recipe_id == recipe_id,
                            versions.c.version.in_(
                                (draft.based_on, draft.published_version)
                            ),
                        )
                    )
                ).all()
            )
        if len(documents) != 2:
            raise EditError(409, "A published version is missing.")
        return carry(
            documents[draft.based_on],
            draft.document,
            documents[draft.published_version],
        )

    async def _lock_draft(
        self, connection: AsyncConnection, recipe_id: UUID, version: int
    ) -> Any:
        versions = tables.recipe_versions
        row = (
            await connection.execute(
                select(versions.c.status, versions.c.sha256, versions.c.author)
                .where(versions.c.recipe_id == recipe_id, versions.c.version == version)
                .with_for_update()
            )
        ).first()
        if row is None:
            raise EditError(404, "There is no such draft.")
        if row.status != "draft":
            raise EditError(
                409,
                f"v{version} is {row.status.replace('_', ' ')} and can't be edited.",
            )
        return row

    # -------------------------------------------------------------- changesets

    async def open_changeset(self, person: Person, title: str) -> UUID:
        need(person, EDITORS, "open a changeset")
        title = _title(title)
        now = _now()
        async with self._write() as connection:
            changeset = await connection.scalar(
                insert(tables.changesets)
                .values(
                    title=title,
                    status="open",
                    author=person.email,
                    created_at=now,
                    updated_at=now,
                )
                .returning(tables.changesets.c.id)
            )
            await _audit(connection, person, "open", "changeset", changeset, None)
        return UUID(str(changeset))

    async def rename(self, person: Person, changeset: UUID, title: str) -> None:
        need(person, EDITORS, "rename a changeset")
        title = _title(title)
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "open")
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, row.author, "changeset")
            await connection.execute(
                update(tables.changesets)
                .where(tables.changesets.c.id == changeset)
                .values(title=title, updated_at=_now())
            )
            await _audit(
                connection,
                person,
                "rename",
                "changeset",
                changeset,
                None,
                {"title": title},
            )

    async def add_recipe(
        self, person: Person, changeset: UUID, recipe_id: UUID
    ) -> None:
        """Put the recipe's draft in the changeset."""
        need(person, EDITORS, "change a changeset")
        versions, members = tables.recipe_versions, tables.changeset_versions
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "open")
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, row.author, "changeset")
            draft = (
                await connection.execute(
                    select(versions.c.version, versions.c.author)
                    .where(
                        versions.c.recipe_id == recipe_id, versions.c.status == "draft"
                    )
                    .with_for_update()
                )
            ).first()
            if draft is None:
                raise EditError(409, "Start a draft of this recipe first.")
            elsewhere = await connection.scalar(
                select(members.c.changeset_id).where(
                    members.c.recipe_id == recipe_id, members.c.version == draft.version
                )
            )
            if elsewhere == changeset:
                return
            if elsewhere is not None:
                raise EditError(409, "This draft is already in another changeset.")
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, draft.author, "draft")
                await _refuse_unless_image(connection, recipe_id, draft.version)
            await connection.execute(
                insert(members).values(
                    changeset_id=changeset, recipe_id=recipe_id, version=draft.version
                )
            )
            await _changed(connection, changeset)
            await _audit(
                connection,
                person,
                "add recipe",
                "changeset",
                changeset,
                None,
                {"recipe_id": str(recipe_id), "version": draft.version},
            )

    async def remove_recipe(
        self, person: Person, changeset: UUID, recipe_id: UUID
    ) -> None:
        need(person, EDITORS, "change a changeset")
        members = tables.changeset_versions
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "open")
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, row.author, "changeset")
            removed = await connection.execute(
                members.delete().where(
                    members.c.changeset_id == changeset,
                    members.c.recipe_id == recipe_id,
                )
            )
            if removed.rowcount == 0:
                raise EditError(404, "That recipe isn't in this changeset.")
            await _changed(connection, changeset)
            await _audit(
                connection,
                person,
                "remove recipe",
                "changeset",
                changeset,
                None,
                {"recipe_id": str(recipe_id)},
            )

    async def check(self, person: Person, changeset: UUID) -> ChangesetDetail:
        """Run the checks and store the report. Allowed while open; on a
        submitted changeset it refreshes the evidence for the reviewer."""
        need(person, EDITORS, "check a changeset")
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "open", "submitted")
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, row.author, "changeset")
            await self._run_checks(connection, person, row.id)
        return await self.detail(changeset)

    async def submit(self, person: Person, changeset: UUID) -> ChangesetDetail:
        """Check, and if everything passes, freeze the drafts for review.

        The report is stored either way, so the writer sees why a submit was
        refused. The freeze then happens only if nothing changed since that
        check.
        """
        need(person, EDITORS, "submit a changeset")
        versions, members = tables.recipe_versions, tables.changeset_versions
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "open")
            if person.role is Role.PHOTOS:
                _refuse_unless_own(person, row.author, "changeset")
            behind = await _out_of_date(connection, changeset)
            behind += await ingredient_drafts.out_of_date(connection, changeset)
            if behind:
                raise EditError(
                    409,
                    f"{', '.join(behind)} was published again since its draft "
                    "started. Update the draft to the new version first.",
                )
            if person.role is Role.PHOTOS:
                if await connection.scalar(
                    select(func.count()).select_from(
                        ingredient_drafts.held(changeset).subquery()
                    )
                ):
                    raise EditError(403, "The photo token can't submit ingredients.")
                for recipe_id, version in (
                    await connection.execute(
                        select(members.c.recipe_id, members.c.version).where(
                            members.c.changeset_id == changeset
                        )
                    )
                ).all():
                    await _refuse_unless_image(connection, recipe_id, version)
            unchecked = await _unchecked_carries(connection, changeset)
            if unchecked:
                raise EditError(
                    409,
                    f"{', '.join(unchecked)} kept your edits where the new "
                    "published version changed the same place. Look at each "
                    "one in the editor first.",
                )
            passed = await self._run_checks(connection, person, changeset)
        if passed is None:
            raise EditError(
                409, "Add a recipe or an ingredient to the changeset first."
            )
        if not passed:
            raise EditError(
                422, "The checks found problems. Fix them and submit again."
            )
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "open")
            if row.checked_hash != await self._current_hash(connection, changeset):
                raise EditError(
                    409, "The changeset changed while it was checked. Submit again."
                )
            # Someone may have run the checks again in between: go by the
            # report that is stored now.
            if not (row.report or {}).get("passed"):
                raise EditError(
                    422, "The checks found problems. Fix them and submit again."
                )
            held = select(members.c.recipe_id, members.c.version).where(
                members.c.changeset_id == changeset
            )
            await connection.execute(
                update(versions)
                .where(
                    versions.c.status == "draft",
                    func.row(versions.c.recipe_id, versions.c.version).in_(held),
                )
                .values(status="in_review")
            )
            ingredients = tables.ingredient_versions
            await connection.execute(
                update(ingredients)
                .where(
                    ingredients.c.status == "draft",
                    func.row(ingredients.c.ingredient_id, ingredients.c.version).in_(
                        ingredient_drafts.held(changeset)
                    ),
                )
                .values(status="in_review")
            )
            now = _now()
            await connection.execute(
                update(tables.changesets)
                .where(tables.changesets.c.id == changeset)
                .values(status="submitted", submitted_at=now, updated_at=now)
            )
            await _audit(connection, person, "submit", "changeset", changeset, None)
        return await self.detail(changeset)

    async def withdraw(self, person: Person, changeset: UUID) -> None:
        """Close the changeset. Versions in review become rejected; drafts stay
        drafts, out of the changeset, so the work isn't lost."""
        need(person, EDITORS, "withdraw a changeset")
        versions, members = tables.recipe_versions, tables.changeset_versions
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "open", "submitted")
            # Withdrawing a submitted changeset rejects its versions, so it is
            # for whoever opened it or a reviewer, not any writer.
            if row.author != person.email and person.role not in REVIEWERS:
                raise EditError(
                    403,
                    "Only whoever opened this changeset or a reviewer can withdraw it.",
                )
            held = select(members.c.recipe_id, members.c.version).where(
                members.c.changeset_id == changeset
            )
            if row.status == "submitted":
                await connection.execute(
                    update(versions)
                    .where(
                        versions.c.status == "in_review",
                        func.row(versions.c.recipe_id, versions.c.version).in_(held),
                    )
                    .values(status="rejected")
                )
                ingredients = tables.ingredient_versions
                await connection.execute(
                    update(ingredients)
                    .where(
                        ingredients.c.status == "in_review",
                        func.row(
                            ingredients.c.ingredient_id, ingredients.c.version
                        ).in_(ingredient_drafts.held(changeset)),
                    )
                    .values(status="rejected")
                )
            else:
                await connection.execute(
                    members.delete().where(members.c.changeset_id == changeset)
                )
                members_i = tables.changeset_ingredient_versions
                await connection.execute(
                    members_i.delete().where(members_i.c.changeset_id == changeset)
                )
            await connection.execute(
                update(tables.changesets)
                .where(tables.changesets.c.id == changeset)
                .values(status="withdrawn", updated_at=_now())
            )
            await _audit(connection, person, "withdraw", "changeset", changeset, None)

    async def carry_changeset(self, person: Person, changeset: UUID) -> UUID:
        """A submitted changeset whose recipes were published again since:
        withdraw it and open "<title> (updated)" with every draft carried onto
        the version published now (admin.carry). Submitted versions are
        frozen, so this is the only way forward that keeps the work. The new
        changeset is checked and reviewed again; ticks don't carry over.
        """
        need(person, WRITERS, "update a changeset")
        sets, versions, heads, members = (
            tables.changesets,
            tables.recipe_versions,
            tables.recipe_heads,
            tables.changeset_versions,
        )
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "submitted")
            if row.author != person.email and person.role not in REVIEWERS:
                raise EditError(
                    403,
                    "Only whoever opened this changeset or a reviewer can update it.",
                )
            held = (
                await connection.execute(
                    select(
                        versions.c.recipe_id,
                        versions.c.version,
                        versions.c.document,
                        versions.c.based_on,
                        versions.c.author,
                        versions.c.sha256,
                        heads.c.published_version,
                        heads.c.status.label("head_status"),
                    )
                    .join(
                        members,
                        and_(
                            members.c.recipe_id == versions.c.recipe_id,
                            members.c.version == versions.c.version,
                        ),
                    )
                    .join(heads, heads.c.id == versions.c.recipe_id)
                    .where(members.c.changeset_id == changeset)
                    .order_by(versions.c.recipe_id)
                )
            ).all()
            # The same per-recipe lock a draft start takes, in a fixed order.
            for h in held:
                await connection.execute(
                    select(
                        func.pg_advisory_xact_lock(
                            func.hashtextextended(str(h.recipe_id), 0)
                        )
                    )
                )
            if await ingredient_drafts.out_of_date(connection, changeset):
                raise EditError(
                    409,
                    "An ingredient in this changeset was published again. "
                    "Withdraw it and start a new draft of that ingredient.",
                )
            if any(h.head_status != "live" for h in held):
                raise EditError(409, "A recipe in this changeset is retired.")
            if all(h.based_on == h.published_version for h in held):
                raise EditError(409, "Every recipe in this changeset is up to date.")
            await connection.execute(
                update(versions)
                .where(
                    versions.c.status == "in_review",
                    func.row(versions.c.recipe_id, versions.c.version).in_(
                        select(members.c.recipe_id, members.c.version).where(
                            members.c.changeset_id == changeset
                        )
                    ),
                )
                .values(status="rejected")
            )
            now = _now()
            await connection.execute(
                update(sets)
                .where(sets.c.id == changeset)
                .values(status="withdrawn", updated_at=now)
            )
            title = _title(f"{row.title[:110]} (updated)")
            new_set = await connection.scalar(
                insert(sets)
                .values(
                    title=title,
                    status="open",
                    author=person.email,
                    created_at=now,
                    updated_at=now,
                )
                .returning(sets.c.id)
            )
            bases = {
                (r.recipe_id, r.version): r.document
                for r in await connection.execute(
                    select(
                        versions.c.recipe_id, versions.c.version, versions.c.document
                    ).where(
                        func.row(versions.c.recipe_id, versions.c.version).in_(
                            [(h.recipe_id, h.based_on) for h in held]
                            + [(h.recipe_id, h.published_version) for h in held]
                        )
                    )
                )
            }
            for h in held:
                carried = carry(
                    bases[(h.recipe_id, h.based_on)],
                    h.document,
                    bases[(h.recipe_id, h.published_version)],
                )
                authors = await _version_authors(
                    connection, h.recipe_id, h.version, h.author
                )
                authors.add(row.author)
                latest = await connection.scalar(
                    select(func.max(versions.c.version)).where(
                        versions.c.recipe_id == h.recipe_id
                    )
                )
                new = int(latest) + 1
                sha = digest(carried.document)
                await _insert_draft(
                    connection,
                    insert(versions).values(
                        recipe_id=h.recipe_id,
                        version=new,
                        document=carried.document,
                        schema_version=RECIPE_SCHEMA,
                        sha256=sha,
                        status="draft",
                        based_on=h.published_version,
                        author=h.author,
                        created_at=now,
                    ),
                )
                await connection.execute(
                    insert(members).values(
                        changeset_id=new_set, recipe_id=h.recipe_id, version=new
                    )
                )
                await _audit(
                    connection,
                    person,
                    "carry draft",
                    "recipe",
                    h.recipe_id,
                    new,
                    {
                        "from_version": h.version,
                        "from_based_on": h.based_on,
                        "onto": h.published_version,
                        "authors": sorted(authors),
                        "mine": carried.mine,
                        "theirs": carried.theirs,
                        "both": carried.both,
                        "conflicts": carried.conflicts,
                    },
                    before=h.sha256,
                    after=sha,
                )
            await _audit(
                connection,
                person,
                "withdraw",
                "changeset",
                changeset,
                None,
                {"carried_to": str(new_set)},
            )
            await _audit(
                connection,
                person,
                "open",
                "changeset",
                new_set,
                None,
                {"carried_from": str(changeset)},
            )
        return UUID(str(new_set))

    async def tick(
        self, person: Person, changeset: UUID, line: str | Sequence[str], reason: str
    ) -> ChangesetDetail:
        """A reviewer confirms looser lines of a submitted changeset: one, or
        a group at once (every recipe an ingredient change reaches the same
        way), each recorded as its own tick.

        No one reviews their own work, except the owner of a one-person team,
        with a typed reason that the audit log keeps (ADR-0028 D4).
        """
        need(person, REVIEWERS, "confirm a looser food-rule change")
        reason = reason.strip()
        if len(reason) > MAX_REASON:
            raise EditError(422, f"Keep the reason under {MAX_REASON} characters.")
        async with self._write() as connection:
            row = await self._lock_changeset(connection, changeset, "submitted")
            current = await self._current_hash(connection, changeset)
            if row.report is None or row.checked_hash != current:
                raise EditError(409, "Run the checks again before confirming.")
            lines = [line] if isinstance(line, str) else list(dict.fromkeys(line))
            if not lines:
                raise EditError(422, "Say which line to confirm.")
            known = set(row.report.get("looser_lines", []))
            if any(each not in known for each in lines):
                raise EditError(404, "That line isn't in the current report.")
            authors = await _authors(connection, changeset, row.author)
            own = person.email in authors
            if own and person.role != Role.OWNER:
                raise EditError(403, "Someone else must confirm changes you wrote.")
            if own and not reason:
                raise EditError(
                    422,
                    "You wrote this change: say why it is right, for the audit log.",
                )
            ticks = tables.changeset_ticks
            done = set(
                await connection.scalars(
                    select(ticks.c.line).where(
                        ticks.c.changeset_id == changeset,
                        ticks.c.line.in_(lines),
                        ticks.c.looser_digest == row.looser_digest,
                    )
                )
            )
            for each in lines:
                if each in done:
                    continue
                await connection.execute(
                    insert(ticks).values(
                        changeset_id=changeset,
                        line=each,
                        looser_digest=row.looser_digest,
                        actor=person.email,
                        at=_now(),
                        reason=reason,
                    )
                )
                await _audit(
                    connection,
                    person,
                    "confirm looser line",
                    "changeset",
                    changeset,
                    None,
                    {"line": each, "own_work": own, "reason": reason},
                )
        return await self.detail(changeset)

    async def request_publish(
        self, person: Person, changeset: UUID, reason: str
    ) -> ChangesetDetail:
        """Ask the publisher to publish a reviewed changeset (ADR-0028 rule 4).

        The admin can only ask: the publisher job checks everything again
        itself and records what happened on the request. These checks only
        spare a person a request that would certainly be refused.
        """
        need(person, PUBLISHERS, "publish")
        reason = reason.strip()
        if len(reason) > MAX_REASON:
            raise EditError(422, f"Keep the reason under {MAX_REASON} characters.")
        async with self._write() as connection:
            if not await _publishing_on(connection):
                raise EditError(
                    409,
                    "Publishing is off: recipes still come from Git until the switch.",
                )
            row = await self._lock_changeset(connection, changeset, "submitted")
            if await ingredient_drafts.members_to_check(
                connection, changeset
            ) and not await _ingredient_publishing_on(connection):
                raise EditError(
                    409,
                    "Ingredient publishing is off: the catalog still comes from Git "
                    "until its switch-over.",
                )
            current = await self._current_hash(connection, changeset)
            if row.report is None or row.checked_hash != current:
                raise EditError(409, "Run the checks again before publishing.")
            if not row.report.get("passed"):
                raise EditError(422, "The checks found problems.")
            ticks = tables.changeset_ticks
            ticked = set(
                (
                    await connection.scalars(
                        select(ticks.c.line).where(
                            ticks.c.changeset_id == changeset,
                            ticks.c.looser_digest == row.looser_digest,
                        )
                    )
                ).all()
            )
            unticked = [
                line
                for line in row.report.get("looser_lines", [])
                if line not in ticked
            ]
            if unticked:
                raise EditError(
                    409, f"{len(unticked)} looser line(s) still need a reviewer."
                )
            own = person.email in await _authors(connection, changeset, row.author)
            if own and person.role != Role.OWNER:
                raise EditError(403, "Someone else must publish changes you wrote.")
            requests = tables.publish_requests
            waiting = (
                await connection.execute(
                    select(requests.c.id, requests.c.status).where(
                        requests.c.changeset_id == changeset,
                        requests.c.status.in_(("pending", "running")),
                    )
                )
            ).first()
            if waiting is not None and waiting.status == "running":
                raise EditError(409, "This changeset is being published right now.")
            if waiting is not None:
                # Still pending: the job didn't start, or refused to run
                # during a deploy. Asking again keeps the request and the
                # route starts the job again.
                await _audit(
                    connection,
                    person,
                    "retry publish",
                    "changeset",
                    changeset,
                    None,
                    {"request": str(waiting.id)},
                )
            else:
                if own and not reason:
                    raise EditError(
                        422,
                        "You wrote this change: say why you are publishing it "
                        "yourself.",
                    )
                await _new_request(connection, person, changeset, reason, own=own)
        return await self.detail(changeset)

    # ------------------------------------------------------------------- reads

    async def changesets(self, status: str | None = None) -> list[ChangesetRow]:
        sets, members = tables.changesets, tables.changeset_versions
        count = (
            select(func.count())
            .where(members.c.changeset_id == sets.c.id)
            .scalar_subquery()
            .label("recipe_count")
        )
        ingredient_members = tables.changeset_ingredient_versions
        ingredient_count = (
            select(func.count())
            .where(ingredient_members.c.changeset_id == sets.c.id)
            .scalar_subquery()
            .label("ingredient_count")
        )
        statement = (
            select(sets, count, ingredient_count)
            .order_by(sets.c.updated_at.desc())
            .limit(200)
        )
        if status == "open":
            statement = statement.where(sets.c.status.in_(("open", "submitted")))
        elif status:
            statement = statement.where(sets.c.status == status)
        async with self.engine.connect() as connection:
            rows = await connection.execute(statement)
            return [ChangesetRow(**row._mapping) for row in rows]

    async def detail(self, changeset: UUID) -> ChangesetDetail:
        sets, members, versions = (
            tables.changesets,
            tables.changeset_versions,
            tables.recipe_versions,
        )
        async with self.engine.connect() as connection:
            row = (
                await connection.execute(
                    select(
                        sets,
                        select(func.count())
                        .where(members.c.changeset_id == sets.c.id)
                        .scalar_subquery()
                        .label("recipe_count"),
                        select(func.count())
                        .where(
                            tables.changeset_ingredient_versions.c.changeset_id
                            == sets.c.id
                        )
                        .scalar_subquery()
                        .label("ingredient_count"),
                    ).where(sets.c.id == changeset)
                )
            ).first()
            if row is None:
                raise EditError(404, "There is no such changeset.")
            drafts = await connection.execute(
                select(
                    versions.c.recipe_id,
                    versions.c.version,
                    versions.c.based_on,
                    versions.c.status,
                    versions.c.author,
                    versions.c.created_at,
                    versions.c.document,
                    members.c.changeset_id,
                    tables.recipe_heads.c.published_version,
                )
                .join(
                    members,
                    and_(
                        members.c.recipe_id == versions.c.recipe_id,
                        members.c.version == versions.c.version,
                    ),
                )
                .join(
                    tables.recipe_heads,
                    tables.recipe_heads.c.id == versions.c.recipe_id,
                )
                .where(members.c.changeset_id == changeset)
                .order_by(versions.c.document["name"].astext)
            )
            ticks = tables.changeset_ticks
            given = await connection.execute(
                select(ticks.c.line, ticks.c.actor, ticks.c.at, ticks.c.reason)
                .where(
                    ticks.c.changeset_id == changeset,
                    ticks.c.looser_digest == row.looser_digest,
                )
                .order_by(ticks.c.id)
            )
            current = await self._current_hash(connection, changeset)
            requests = tables.publish_requests
            asked = await connection.execute(
                select(
                    requests.c.id,
                    requests.c.requested_by,
                    requests.c.requested_at,
                    requests.c.reason,
                    requests.c.status,
                    requests.c.started_at,
                    requests.c.finished_at,
                    requests.c.outcome,
                    requests.c.publish_counter,
                )
                .where(requests.c.changeset_id == changeset)
                .order_by(requests.c.requested_at)
            )
            return ChangesetDetail(
                changeset=ChangesetRow(**row._mapping),
                drafts=[DraftRow(**d._mapping) for d in drafts],
                ticks=[Tick(**t._mapping) for t in given],
                report_current=row.report is not None and row.checked_hash == current,
                requests=[PublishRequestRow(**r._mapping) for r in asked],
                publishing_on=await _publishing_on(connection),
                ingredients=await ingredient_drafts.member_rows(connection, changeset),
                ingredient_publishing_on=await _ingredient_publishing_on(connection),
            )

    # ----------------------------------------------------------------- helpers

    async def _lock_changeset(
        self, connection: AsyncConnection, changeset: UUID, *statuses: str
    ) -> Any:
        row = (
            await connection.execute(
                select(tables.changesets)
                .where(tables.changesets.c.id == changeset)
                .with_for_update()
            )
        ).first()
        if row is None:
            raise EditError(404, "There is no such changeset.")
        if row.status not in statuses:
            raise EditError(409, f"This changeset is {row.status}.")
        return row

    async def _drafts_to_check(
        self, connection: AsyncConnection, changeset: UUID
    ) -> list[Draft]:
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

    async def _catalog_hash(self, connection: AsyncConnection) -> str:
        """The hash of the catalog the checks read: the published state's,
        so the report names exactly what it was checked against (and the
        admin login needs no grant on catalog_state)."""
        del connection
        return (await self.store.state()).catalog.content_hash

    async def _current_hash(self, connection: AsyncConnection, changeset: UUID) -> str:
        drafts = await self._drafts_to_check(connection, changeset)
        ingredients = await ingredient_drafts.members_to_check(connection, changeset)
        return checked_hash(drafts, await self._catalog_hash(connection), ingredients)

    async def _run_checks(
        self, connection: AsyncConnection, person: Person, changeset: UUID
    ) -> bool | None:
        """Check and store the report; None when the changeset holds nothing."""
        drafts = await self._drafts_to_check(connection, changeset)
        ingredients = await ingredient_drafts.members_to_check(connection, changeset)
        if not drafts and not ingredients:
            return None
        state = await self.store.state()
        published = await read_published(connection)
        # Seconds of parsing for an ingredient change: off the event loop.
        checked = await asyncio.to_thread(
            check_changeset,
            drafts,
            published,
            state.catalog,
            state.nutrition,
            await self._catalog_hash(connection),
            ingredients,
        )
        now = _now()
        await connection.execute(
            update(tables.changesets)
            .where(tables.changesets.c.id == changeset)
            .values(
                report=checked.report,
                checked_at=now,
                checked_hash=checked.checked_hash,
                looser_digest=checked.looser_digest,
                updated_at=now,
            )
        )
        await _audit(
            connection,
            person,
            "check",
            "changeset",
            changeset,
            None,
            {"passed": checked.passed, "looser": len(checked.report["looser_lines"])},
        )
        return checked.passed


class _WriteTransaction:
    """`async with` a connection in a READ WRITE transaction, committed on exit."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def __aenter__(self) -> AsyncConnection:
        # The engine's begin hook (infra.database) sends SET TRANSACTION READ
        # WRITE before its own SET LOCALs: Postgres refuses it after any
        # other statement in the transaction.
        self._context = self.engine.execution_options(**{READ_WRITE: True}).begin()
        return await self._context.__aenter__()

    async def __aexit__(self, *exc: object) -> None:
        await self._context.__aexit__(*exc)  # type: ignore[arg-type]


def _validate_shape(recipe_id: UUID, document: Mapping[str, Any]) -> None:
    if not isinstance(document, Mapping):
        raise EditError(422, "A recipe must be an object.")
    if str(document.get("id")) != str(recipe_id):
        raise EditError(422, "A draft can't change the recipe's id.")
    size = len(json.dumps(document, ensure_ascii=False).encode("utf-8"))
    if size > MAX_DOCUMENT_BYTES:
        raise EditError(413, "This recipe is too large to save.")


def _title(title: str) -> str:
    title = " ".join(title.split())
    if not 1 <= len(title) <= 120:
        raise EditError(422, "A title is 1 to 120 characters.")
    return title


async def _touch_changeset_of(
    connection: AsyncConnection, recipe_id: UUID, version: int
) -> None:
    members = tables.changeset_versions
    changeset = await connection.scalar(
        select(members.c.changeset_id).where(
            members.c.recipe_id == recipe_id, members.c.version == version
        )
    )
    if changeset is not None:
        await _changed(connection, changeset)


async def _insert_draft(connection: AsyncConnection, statement: Any) -> None:
    """Insert a new draft. A draft started at the same moment by someone else
    takes the same version number (primary key) or trips the one-pending-
    version index: either way it is the refusal the check before it gives."""
    try:
        await connection.execute(statement)
    except IntegrityError as error:
        constraint = str(error.orig)
        if "pk_recipe_versions" in constraint or (
            "ix_recipe_versions_recipe_id_pending" in constraint
        ):
            raise EditError(
                409, "Someone else just started a draft of this recipe."
            ) from error
        raise


async def _new_request(
    connection: AsyncConnection,
    person: Person,
    changeset: UUID,
    reason: str,
    *,
    own: bool,
) -> None:
    try:
        async with connection.begin_nested():
            request = (
                await connection.execute(
                    insert(tables.publish_requests)
                    .values(
                        changeset_id=changeset,
                        requested_by=person.email,
                        requested_at=_now(),
                        reason=reason,
                    )
                    .returning(tables.publish_requests.c.id)
                )
            ).scalar_one()
    except IntegrityError as error:
        raise EditError(409, "This changeset is already waiting to publish.") from error
    await _audit(
        connection,
        person,
        "request publish",
        "changeset",
        changeset,
        None,
        {"request": str(request), "own_work": own, "reason": reason},
    )


async def _out_of_date(connection: AsyncConnection, changeset: UUID) -> list[str]:
    """Names of the changeset's recipes published again since their draft
    started (during the parallel run, from Git)."""
    versions, heads, members = (
        tables.recipe_versions,
        tables.recipe_heads,
        tables.changeset_versions,
    )
    return list(
        (
            await connection.scalars(
                select(versions.c.document["name"].astext)
                .join(
                    members,
                    and_(
                        members.c.recipe_id == versions.c.recipe_id,
                        members.c.version == versions.c.version,
                    ),
                )
                .join(heads, heads.c.id == versions.c.recipe_id)
                .where(
                    members.c.changeset_id == changeset,
                    versions.c.based_on != heads.c.published_version,
                )
                .order_by(versions.c.document["name"].astext)
            )
        ).all()
    )


async def _refuse_unless_image(
    connection: AsyncConnection,
    recipe_id: UUID,
    version: int,
    document: Mapping[str, Any] | None = None,
) -> None:
    """The photo token's limit (ADR-0028 rule 8): a draft may differ from the
    version it is based on only in `image`. `document` is the one about to
    be saved; by default, the draft as stored."""
    versions = tables.recipe_versions
    row = (
        await connection.execute(
            select(versions.c.document, versions.c.based_on).where(
                versions.c.recipe_id == recipe_id, versions.c.version == version
            )
        )
    ).one()
    base = await connection.scalar(
        select(versions.c.document).where(
            versions.c.recipe_id == recipe_id, versions.c.version == row.based_on
        )
    )
    mine = row.document if document is None else document
    if not _only_image(base or {}, mine):
        raise EditError(403, "The photo token can only change a recipe's photo.")


def _only_image(base: Mapping[str, Any], document: Mapping[str, Any]) -> bool:
    """Everything but `image` as in `base`, and `image` absent or a well-formed
    photo record (version, sizes, alt: nothing that could point elsewhere)."""
    keys = (set(base) | set(document)) - {"image"}
    if not all(base.get(k) == document.get(k) for k in keys):
        return False
    problems: list[str] = []
    parse_image(document.get("image"), problems)
    return not problems


def _refuse_unless_own(person: Person, author: str, what: str) -> None:
    """The photo token works only on drafts and changesets it started, so it
    can never overwrite, discard or move a person's work."""
    if author != person.email:
        raise EditError(
            409,
            f"Someone else started this {what}, so the photo token can't change it.",
        )


async def _last_carry(
    connection: AsyncConnection, recipe_id: UUID, version: int
) -> tuple[dict[str, Any], bool] | None:
    """The detail of the carry that made this version, and whether someone
    has since looked at its conflicts ("check carry")."""
    audit = tables.audit_log
    rows = (
        await connection.execute(
            select(audit.c.action, audit.c.detail)
            .where(
                audit.c.entity == "recipe",
                audit.c.entity_id == str(recipe_id),
                audit.c.version == version,
                audit.c.action.in_(("carry draft", "check carry")),
            )
            .order_by(audit.c.id.desc())
        )
    ).all()
    for index, row in enumerate(rows):
        if row.action == "carry draft":
            checked = any(r.action == "check carry" for r in rows[:index])
            return dict(row.detail or {}), checked
    return None


async def _unchecked_carries(connection: AsyncConnection, changeset: UUID) -> list[str]:
    """Names of the changeset's recipes whose carry left conflicts nobody
    has looked at yet."""
    versions, members = tables.recipe_versions, tables.changeset_versions
    rows = (
        await connection.execute(
            select(
                versions.c.recipe_id,
                versions.c.version,
                versions.c.document["name"].astext.label("name"),
            )
            .join(
                members,
                and_(
                    members.c.recipe_id == versions.c.recipe_id,
                    members.c.version == versions.c.version,
                ),
            )
            .where(members.c.changeset_id == changeset)
            .order_by(versions.c.document["name"].astext)
        )
    ).all()
    names = []
    for row in rows:
        found = await _last_carry(connection, row.recipe_id, row.version)
        if found is not None and found[0].get("both") and not found[1]:
            names.append(row.name)
    return names


async def _publishing_on(connection: AsyncConnection) -> bool:
    source = await connection.scalar(select(tables.catalog_state.c.recipes_source))
    return source == "database"


async def _ingredient_publishing_on(connection: AsyncConnection) -> bool:
    source = await connection.scalar(select(tables.catalog_state.c.ingredients_source))
    return source == "database"


async def _authors(
    connection: AsyncConnection, changeset: UUID, opener: str
) -> set[str]:
    """Everyone who wrote part of the change (ADR-0028 D4): who opened the
    changeset, each version's author, and everyone who started or saved one
    of the member versions (anyone may save into a draft). publish_changeset()
    counts the same people."""
    members, versions, audit = (
        tables.changeset_versions,
        tables.recipe_versions,
        tables.audit_log,
    )
    authors = set(
        (
            await connection.scalars(
                select(versions.c.author)
                .join(
                    members,
                    and_(
                        members.c.recipe_id == versions.c.recipe_id,
                        members.c.version == versions.c.version,
                    ),
                )
                .where(members.c.changeset_id == changeset)
            )
        ).all()
    ) | {opener}
    authors |= set(
        (
            await connection.scalars(
                select(audit.c.actor)
                .distinct()
                .where(
                    audit.c.entity == "recipe",
                    audit.c.action.in_(("start draft", "save draft")),
                    func.row(audit.c.entity_id, audit.c.version).in_(
                        select(
                            cast(members.c.recipe_id, Text), members.c.version
                        ).where(members.c.changeset_id == changeset)
                    ),
                )
            )
        ).all()
    )
    authors |= set(
        (
            await connection.scalars(
                select(func.jsonb_array_elements_text(audit.c.detail["authors"])).where(
                    audit.c.entity == "recipe",
                    audit.c.action == "carry draft",
                    func.jsonb_typeof(audit.c.detail["authors"]) == "array",
                    func.row(audit.c.entity_id, audit.c.version).in_(
                        select(
                            cast(members.c.recipe_id, Text), members.c.version
                        ).where(members.c.changeset_id == changeset)
                    ),
                )
            )
        ).all()
    )
    return authors | await ingredient_drafts.authors(connection, changeset)


async def _version_authors(
    connection: AsyncConnection, recipe_id: UUID, version: int, author: str
) -> set[str]:
    """Everyone who wrote one version: its author, whoever started or saved
    it, and whoever wrote the draft it was carried from."""
    audit = tables.audit_log
    mine = and_(
        audit.c.entity == "recipe",
        audit.c.entity_id == str(recipe_id),
        audit.c.version == version,
    )
    found = {author}
    found |= set(
        (
            await connection.scalars(
                select(audit.c.actor).where(
                    mine, audit.c.action.in_(("start draft", "save draft"))
                )
            )
        ).all()
    )
    found |= set(
        (
            await connection.scalars(
                select(func.jsonb_array_elements_text(audit.c.detail["authors"])).where(
                    mine,
                    audit.c.action == "carry draft",
                    func.jsonb_typeof(audit.c.detail["authors"]) == "array",
                )
            )
        ).all()
    )
    return found
