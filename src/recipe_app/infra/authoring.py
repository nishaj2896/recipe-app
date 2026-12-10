"""The authoring side of ADR-0028: versions, heads, audit log, publish log.

Until the flip (phase 3a) the data files are still the source of truth, and
`db sync` records them here: every recipe or ingredient document whose
digest differs from its published version becomes a new published version by
the `git import` author, the old one is marked superseded, and each change is
written to the audit log. `read_published` rebuilds the documents from the
published versions, so `export_files` can write the files back from the
database and the parallel run (phase 2) can compare them byte for byte.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import Table, and_, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from recipe_app.infra import tables
from recipe_app.infra.documents import (
    INGREDIENT_SCHEMA,
    RECIPE_SCHEMA,
    Documents,
    IngredientDocument,
    RecipeDocument,
    digest,
    export_files,
    load_documents,
)

# The author and publisher of every version the sync records from the files.
GIT_IMPORT = "git import"


@dataclass(frozen=True, slots=True)
class RecordReport:
    recipes: tuple[UUID, ...]  # recipes with a new published version
    ingredients: tuple[str, ...]  # ingredients with a new published version


@dataclass(frozen=True, slots=True)
class _Side:
    entity: str
    heads: Table
    versions: Table
    key: str  # the versions column that names the head
    schema_version: int


_RECIPES = _Side(
    "recipe", tables.recipe_heads, tables.recipe_versions, "recipe_id", RECIPE_SCHEMA
)
_INGREDIENTS = _Side(
    "ingredient",
    tables.ingredient_heads,
    tables.ingredient_versions,
    "ingredient_id",
    INGREDIENT_SCHEMA,
)


@dataclass(frozen=True, slots=True)
class _Entry:
    id: Any  # UUID for a recipe, str for an ingredient
    place: Mapping[str, Any]  # the head's placing columns
    document: Mapping[str, Any]
    retired: bool


async def record_versions(
    connection: AsyncConnection,
    documents: Documents,
    *,
    content_hash: str,
    now: datetime,
    actor: str = GIT_IMPORT,
) -> RecordReport:
    """Record every changed document as a new published version.

    Runs inside the sync's transaction and under its lock, so two runs never
    race on a version number. A second run over the same files writes nothing.
    """
    recipes = await _record(
        connection,
        _RECIPES,
        [_recipe_entry(item) for item in documents.recipes],
        now=now,
        actor=actor,
    )
    ingredients = await _record(
        connection,
        _INGREDIENTS,
        [_ingredient_entry(item) for item in documents.ingredients],
        now=now,
        actor=actor,
    )
    if recipes or ingredients:
        await connection.execute(
            insert(tables.publish_log).values(
                at=now,
                actor=actor,
                recipe_ids=list(recipes),
                ingredient_ids=list(ingredients),
                content_hash=content_hash,
            )
        )
    return RecordReport(tuple(recipes), tuple(ingredients))


async def read_published(connection: AsyncConnection) -> Documents:
    """The published documents, placed as the mirror writes them."""
    heads, versions = tables.recipe_heads, tables.recipe_versions
    rows = await connection.execute(
        select(heads.c.id, heads.c.file, heads.c.position, versions.c.document).join(
            versions,
            and_(
                versions.c.recipe_id == heads.c.id,
                versions.c.version == heads.c.published_version,
            ),
        )
    )
    recipes = [
        RecipeDocument(str(row.id), row.file, row.position, row.document)
        for row in rows
    ]
    heads, versions = tables.ingredient_heads, tables.ingredient_versions
    rows = await connection.execute(
        select(heads.c.id, heads.c.position, versions.c.document).join(
            versions,
            and_(
                versions.c.ingredient_id == heads.c.id,
                versions.c.version == heads.c.published_version,
            ),
        )
    )
    ingredients = [
        IngredientDocument(row.id, row.position, row.document) for row in rows
    ]
    category = tables.categories
    rows = await connection.execute(
        select(
            category.c.id, category.c.name, category.c.position, category.c.retired
        ).order_by(category.c.position, category.c.id)
    )
    categories = [
        # The files leave `retired` out unless it is true.
        {"id": row.id, "name": row.name, "position": row.position}
        | ({"retired": True} if row.retired else {})
        for row in rows
    ]
    return Documents(recipes, ingredients, tuple(categories))


def _recipe_entry(item: RecipeDocument) -> _Entry:
    return _Entry(
        UUID(item.id),
        {"file": item.file, "position": item.position},
        item.document,
        bool(item.document.get("retired")),
    )


def _ingredient_entry(item: IngredientDocument) -> _Entry:
    return _Entry(
        item.id,
        {"position": item.position},
        item.document,
        bool(item.document["ingredient"].get("retired")),
    )


async def _record(
    connection: AsyncConnection,
    side: _Side,
    entries: Sequence[_Entry],
    *,
    now: datetime,
    actor: str,
) -> list[Any]:
    heads, versions = side.heads, side.versions
    key = versions.c[side.key]
    every = versions.alias("every_version")
    stored: dict[Any, Any] = {
        row.id: row
        for row in await connection.execute(
            select(
                heads,
                versions.c.sha256,
                select(func.max(every.c.version))
                .where(every.c[side.key] == heads.c.id)
                .scalar_subquery()
                .label("latest"),
            ).join(
                versions,
                and_(
                    key == heads.c.id, versions.c.version == heads.c.published_version
                ),
            )
        )
    }

    head_rows: list[dict[str, Any]] = []
    new_versions: list[dict[str, Any]] = []
    superseded: list[tuple[Any, int]] = []
    audit: list[dict[str, Any]] = []
    changed: list[Any] = []
    for entry in entries:
        sha = digest(entry.document)
        status = "retired" if entry.retired else "live"
        old = stored.get(entry.id)
        if old is not None and old.sha256 == sha:
            moved = any(
                getattr(old, name) != value for name, value in entry.place.items()
            )
            if moved or old.status != status:
                head_rows.append(
                    {
                        "id": entry.id,
                        **entry.place,
                        "published_version": old.published_version,
                        "status": status,
                        "updated_at": now,
                    }
                )
            continue
        version = 1 if old is None else old.latest + 1
        changed.append(entry.id)
        head_rows.append(
            {
                "id": entry.id,
                **entry.place,
                "published_version": version,
                "status": status,
                "updated_at": now,
            }
        )
        new_versions.append(
            {
                side.key: entry.id,
                "version": version,
                "document": entry.document,
                "schema_version": side.schema_version,
                "sha256": sha,
                "status": "published",
                "based_on": None if old is None else old.published_version,
                "author": actor,
                "created_at": now,
                "publisher": actor,
                "published_at": now,
            }
        )
        if old is not None:
            superseded.append((entry.id, old.published_version))
        audit.append(
            {
                "at": now,
                "actor": actor,
                "action": "import" if old is None else "publish",
                "entity": side.entity,
                "entity_id": str(entry.id),
                "version": version,
                "before_sha256": None if old is None else old.sha256,
                "after_sha256": sha,
            }
        )

    if head_rows:
        statement = insert(heads)
        await connection.execute(
            statement.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    name: statement.excluded[name]
                    for name in head_rows[0]
                    if name != "id"
                },
            ),
            head_rows,
        )
    # The old version leaves `published` before the new one arrives: at most
    # one published version per head (the partial unique index).
    for entity_id, version in superseded:
        await connection.execute(
            update(versions)
            .where(key == entity_id, versions.c.version == version)
            .values(status="superseded")
        )
    if new_versions:
        await connection.execute(insert(versions), new_versions)
    if audit:
        await connection.execute(insert(tables.audit_log), audit)
    return changed


async def compare_with_files(
    connection: AsyncConnection, data_dir: Path, *, recipes: bool = True
) -> list[str]:
    """Every way the published state differs from the data files (ADR-0028 phase 1).

    With `recipes=False` (once recipes live in the database, phase 3a) only
    the catalog files are compared: `data/recipes` is frozen and no longer
    the source, so a difference there is expected.

    Two independent proofs: the files exported from the database equal the
    files on disk byte for byte, and the documents read from the database
    equal the documents parsed from the files, so a fault in the serializer
    can't hide a difference by writing both sides the same wrong way.
    Neither check is redundant: the document check compares Python values,
    where 1 == 1.0, so only the byte check tells an int from a float.
    """
    published = await read_published(connection)
    problems: list[str] = []

    exported = export_files(published)
    if not recipes:
        exported = {name: text for name, text in exported.items() if "/" not in name}
    on_disk = (
        {f"recipes/{path.name}" for path in (data_dir / "recipes").glob("*.toml")}
        if recipes
        else set()
    ) | {name for name in exported if "/" not in name}
    for name in sorted(on_disk | exported.keys()):
        path = data_dir / name
        if name not in exported:
            problems.append(f"{name}: in data/ but not exported from the database")
        elif not path.exists():
            problems.append(f"{name}: exported from the database but not in data/")
        elif exported[name] != path.read_text(encoding="utf-8"):
            problems.append(f"{name}: differs from the database export")

    files = load_documents(data_dir)
    pairs: list[tuple[str, Sequence[Any], Sequence[Any]]] = [
        ("ingredient", published.ingredients, files.ingredients)
    ]
    if recipes:
        pairs.insert(0, ("recipe", published.recipes, files.recipes))
    for label, mine, theirs in pairs:
        stored = {item.id: item for item in mine}
        wanted = {item.id: item for item in theirs}
        problems.extend(
            f"{label} {key}: only in the database"
            for key in sorted(stored - wanted.keys())
        )
        problems.extend(
            f"{label} {key}: only in the files"
            for key in sorted(wanted - stored.keys())
        )
        problems.extend(
            f"{label} {key}: document or place differs"
            for key in sorted(stored.keys() & wanted.keys())
            if stored[key] != wanted[key]
        )
    return problems
