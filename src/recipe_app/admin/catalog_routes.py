"""The catalog pages' reads (ADR-0028 phase 3b): the ingredient list with its
clean-up filters, and one ingredient with its draft, for the editor.

Everything comes from the published state the admin already keeps in memory
(store.PublishedState), plus one query for the unpublished drafts.
"""

from collections import Counter
from typing import Any

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel
from sqlalchemy import select

from recipe_app.admin.store import AdminStore, PublishedState
from recipe_app.infra import tables

router = APIRouter(prefix="/api/catalog")

# How many recipe names the editor shows under "N recipes use it".
SAMPLE_NAMES = 12


class CategoryOut(BaseModel):
    id: str
    name: str


class CatalogRowOut(BaseModel):
    id: str
    name: str
    search_terms: list[str]
    category: CategoryOut
    ingredient_class: str  # A, B or S
    kind: str | None
    diet: str
    jain: bool
    allergens: list[str]
    # "usda" (a matching record), "closest" (a proxy record), "none" yet.
    nutrition: str
    photo: str | None  # the image version, when it has one
    used_in: int
    retired: bool
    published_version: int
    draft_version: int | None
    draft_status: str | None


class CatalogListOut(BaseModel):
    categories: list[CategoryOut]
    ingredients: list[CatalogRowOut]


class CatalogItemOut(BaseModel):
    row: CatalogRowOut
    document: dict[str, Any]  # the published version
    categories: list[CategoryOut]
    recipe_names: list[str]  # a sample of the recipes that use it


def _store(request: Request) -> AdminStore:
    store: AdminStore = request.app.state.store
    return store


def _usage(state: PublishedState) -> tuple[Counter[str], dict[str, list[str]]]:
    """Which recipes use each ingredient: one walk over the book per
    published state, not one per request."""
    if _USAGE and _USAGE[0][0] is state:
        return _USAGE[0][1]
    found = _walk(state)
    _USAGE[:] = [(state, found)]
    return found


_USAGE: list[tuple[PublishedState, tuple[Counter[str], dict[str, list[str]]]]] = []


def _walk(state: PublishedState) -> tuple[Counter[str], dict[str, list[str]]]:
    counts: Counter[str] = Counter()
    names: dict[str, list[str]] = {}
    for recipe in sorted(
        state.documents.recipes, key=lambda r: str(r.document["name"])
    ):
        for ingredient_id in {
            str(line.get("id")) for line in recipe.document.get("ingredients", [])
        }:
            counts[ingredient_id] += 1
            names.setdefault(ingredient_id, []).append(str(recipe.document["name"]))
    return counts, names


async def _drafts(store: AdminStore) -> dict[str, tuple[int, str]]:
    versions = tables.ingredient_versions
    async with store.engine.connect() as connection:
        rows = await connection.execute(
            select(
                versions.c.ingredient_id, versions.c.version, versions.c.status
            ).where(versions.c.status.in_(("draft", "in_review")))
        )
        return {row.ingredient_id: (row.version, row.status) for row in rows}


async def _heads(store: AdminStore) -> dict[str, int]:
    heads = tables.ingredient_heads
    async with store.engine.connect() as connection:
        rows = await connection.execute(select(heads.c.id, heads.c.published_version))
        return {row.id: row.published_version for row in rows}


def _nutrition(document: dict[str, Any], ingredient_id: str) -> str:
    own = [n for n in document.get("nutrients", []) if n.get("id") == ingredient_id]
    if not own:
        return "none"
    return "closest" if own[0].get("proxy") else "usda"


def _row(
    document: dict[str, Any],
    categories: dict[str, str],
    used_in: int,
    published_version: int,
    draft: tuple[int, str] | None,
) -> CatalogRowOut:
    item = document["ingredient"]
    image = item.get("image") or {}
    return CatalogRowOut(
        id=item["id"],
        name=item["name"],
        search_terms=list(item.get("search_terms", [])),
        category=CategoryOut(
            id=item["category"], name=categories.get(item["category"], item["category"])
        ),
        ingredient_class=item["class"],
        kind=item.get("kind"),
        diet=item["diet"],
        jain=bool(item.get("jain", True)),
        allergens=list(item.get("allergens", [])),
        nutrition=_nutrition(document, item["id"]),
        photo=image.get("version"),
        used_in=used_in,
        retired=bool(item.get("retired")),
        published_version=published_version,
        draft_version=draft[0] if draft else None,
        draft_status=draft[1] if draft else None,
    )


def _categories(state: PublishedState) -> list[CategoryOut]:
    return [
        CategoryOut(id=str(c["id"]), name=str(c["name"]))
        for c in sorted(state.documents.categories, key=lambda c: int(c["position"]))
        if not c.get("retired")
    ]


@router.get("", response_model=CatalogListOut)
async def catalog(request: Request) -> CatalogListOut:
    """Every ingredient, retired ones included, by name. The page filters in
    the browser: 845 rows are a few hundred KB at most."""
    store = _store(request)
    state = await store.state()
    counts, _ = _usage(state)
    drafts, heads = await _drafts(store), await _heads(store)
    names = {c.id: c.name for c in _categories(state)}
    return CatalogListOut(
        categories=_categories(state),
        ingredients=sorted(
            (
                _row(
                    dict(i.document),
                    names,
                    counts[i.id],
                    heads.get(i.id, 0),
                    drafts.get(i.id),
                )
                for i in state.documents.ingredients
            ),
            key=lambda r: r.name.lower(),
        ),
    )


@router.get("/{ingredient_id}", response_model=CatalogItemOut)
async def catalog_item(
    request: Request,
    ingredient_id: str = Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64),
) -> CatalogItemOut:
    store = _store(request)
    state = await store.state()
    found = next(
        (i for i in state.documents.ingredients if i.id == ingredient_id), None
    )
    if found is None:
        raise HTTPException(404, "There is no such ingredient.")
    counts, users = _usage(state)
    drafts, heads = await _drafts(store), await _heads(store)
    categories = _categories(state)
    return CatalogItemOut(
        row=_row(
            dict(found.document),
            {c.id: c.name for c in categories},
            counts[ingredient_id],
            heads.get(ingredient_id, 0),
            drafts.get(ingredient_id),
        ),
        document=dict(found.document),
        categories=categories,
        recipe_names=users.get(ingredient_id, [])[:SAMPLE_NAMES],
    )
