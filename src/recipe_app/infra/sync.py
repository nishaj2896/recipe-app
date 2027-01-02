"""`recipe-app db sync`: write the checked data files to Postgres (ADR-0005 rule 2).

It runs in one transaction, so a failed run changes nothing, and it
recomputes every derived column on every run.

Once recipes live in the database (ADR-0028 phase 3a, `recipes_source` is
'database'), the files give only the catalog: the recipes are the published
versions, read under the publish lock, and the sync recomputes their rows
with this image's code (rule 2a) without writing a recipe version.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any
from uuid import UUID

from sqlalchemy import Table, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from recipe_app.domain.book import parse_recipe_book
from recipe_app.domain.catalog import Ingredient, IngredientCatalog
from recipe_app.domain.content import Amount, RecipeContent
from recipe_app.domain.matching import match_weight
from recipe_app.domain.nutrition import NutritionTables, with_nutrition
from recipe_app.domain.recipe import Recipe
from recipe_app.domain.recipe_search import search_names
from recipe_app.infra import tables
from recipe_app.infra.authoring import read_published, record_versions
from recipe_app.infra.documents import Documents, export_files
from recipe_app.infra.tables import NUTRIENT_GRAMS

# Any fixed number works; every sync takes the same one, so two never interleave.
SYNC_LOCK_KEY = 0x5EC1_9E5


class SyncError(ValueError):
    """The files would delete data that is already published; nothing was written."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        lines = "\n".join(f"- {problem}" for problem in problems)
        super().__init__(f"sync refused:\n{lines}")


@dataclass(frozen=True, slots=True)
class SyncReport:
    categories: int
    ingredients: int
    recipes: int
    content_hash: str
    # Documents with a new published version (ADR-0028); empty without documents.
    new_recipe_versions: int = 0
    new_ingredient_versions: int = 0
    # Where the recipes came from: 'git' (the files) or 'database' (published).
    recipes_source: str = "git"


async def sync(
    engine: AsyncEngine,
    catalog: IngredientCatalog,
    recipes: Sequence[Recipe],
    *,
    now: datetime,
    content: Mapping[UUID, RecipeContent] = MappingProxyType({}),
    documents: Documents | None = None,
    revision: str | None = None,
    nutrition: NutritionTables | None = None,
) -> SyncReport:
    """Make the database hold exactly these files, or raise and change nothing.

    `content` is what a cook needs for each recipe (ADR-0008); the data files
    have it for every recipe, and a recipe without it gets NULLs.
    `documents` are the same files as whole documents; when given, each
    changed one is also recorded as a published version (ADR-0028 phase 1).
    `revision` is the commit the files come from, when known.
    `nutrition` is the nutrition tables: once recipes live in the database,
    the sync reads them from there and must add their nutrition itself (the
    recipes passed in already carry it).
    """
    async with engine.begin() as connection:
        # Held until commit or rollback; a second sync, and a publish, waits here.
        await connection.execute(select(func.pg_advisory_xact_lock(SYNC_LOCK_KEY)))
        source = await recipes_source(connection)
        if source == "database":
            if nutrition is None:
                # Without it every recipe's nutrition columns would go NULL.
                raise SyncError(["recomputing recipes needs the nutrition tables"])
            recipes, content, documents = await _published_recipes(
                connection, catalog, nutrition, documents
            )
        await _refuse_deletions(connection, catalog, recipes)
        with_nutrition_before = await _with_nutrition(connection)

        await _upsert(
            connection,
            tables.categories,
            [
                {
                    "id": item.id,
                    "name": item.name,
                    "position": item.position,
                    "retired": item.retired,
                }
                for item in catalog.categories.values()
            ],
        )
        catalog_rows = ingredient_rows(catalog.by_id.values())
        await _upsert(connection, tables.ingredients, catalog_rows["ingredients"])
        await _replace(
            connection,
            tables.ingredient_search_terms,
            catalog_rows["ingredient_search_terms"],
        )
        rows = recipe_rows(recipes, content)
        await _upsert(connection, tables.recipes, rows["recipes"])
        for child in RECIPE_CHILD_TABLES:
            await _replace(connection, getattr(tables, child), rows[child])
        await _upsert(
            connection,
            tables.catalog_state,
            [
                {
                    "singleton": True,
                    "content_hash": catalog.content_hash,
                    "synced_at": now,
                    "data_revision": revision,
                }
            ],
            key="singleton",
        )
        # A sync must never lose nutrition it had (it once did, in database
        # mode): fewer recipes with numbers rolls the whole sync back.
        with_nutrition_after = await _with_nutrition(connection)
        if with_nutrition_after < with_nutrition_before:
            raise SyncError(
                [
                    f"recipes with nutrition would drop from {with_nutrition_before} "
                    f"to {with_nutrition_after}"
                ]
            )
        recorded = (
            await record_versions(
                connection, documents, content_hash=catalog.content_hash, now=now
            )
            if documents is not None
            else None
        )

    return SyncReport(
        categories=len(catalog.categories),
        ingredients=len(catalog.by_id),
        recipes=len(recipes),
        content_hash=catalog.content_hash,
        new_recipe_versions=len(recorded.recipes) if recorded else 0,
        new_ingredient_versions=len(recorded.ingredients) if recorded else 0,
        recipes_source=source,
    )


async def _with_nutrition(connection: AsyncConnection) -> int:
    found = await connection.scalar(
        select(func.count()).where(tables.recipes.c.kcal.is_not(None))
    )
    return int(found or 0)


async def recipes_source(connection: AsyncConnection) -> str:
    """'git' until the flip migration (ADR-0028 phase 3a), then 'database'."""
    found = await connection.scalar(select(tables.catalog_state.c.recipes_source))
    return str(found or "git")


async def _published_recipes(
    connection: AsyncConnection,
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
    documents: Documents | None,
) -> tuple[Sequence[Recipe], Mapping[UUID, RecipeContent], Documents | None]:
    """The published recipes, read by the app's own loader against this
    catalog and with their nutrition, as the publisher reads them. Their
    documents go back to record_versions unchanged, so no recipe version is
    written."""
    published = await read_published(connection)
    files = export_files(published)
    book = with_nutrition(
        parse_recipe_book(
            [
                (path.removeprefix("recipes/"), text.encode("utf-8"))
                for path, text in sorted(files.items())
                if path.startswith("recipes/")
            ],
            catalog,
        ),
        nutrition,
    )
    if documents is not None:
        documents = Documents(
            recipes=published.recipes,
            ingredients=documents.ingredients,
            categories=documents.categories,
        )
    return book.recipes, book.content, documents


def ingredient_rows(items: Iterable[Ingredient]) -> dict[str, list[dict[str, Any]]]:
    """The read-model rows of these ingredients, table by table."""
    items = list(items)
    return {
        "ingredients": [
            {
                "id": item.id,
                "name": item.name,
                "class": item.ingredient_class.value,
                "kind": item.kind.value if item.kind else None,
                "diet": item.diet.value,
                "category_id": item.category,
                "retired": item.retired,
                "allergens": [allergen.value for allergen in item.allergens],
                "jain": item.jain,
                "image_version": item.image.version if item.image else None,
                "image_sizes": list(item.image.sizes) if item.image else None,
                "image_alt": item.image.alt if item.image else None,
            }
            for item in items
        ],
        "ingredient_search_terms": [
            {"ingredient_id": item.id, "position": position, "term": term}
            for item in items
            for position, term in enumerate(item.search_terms)
        ],
    }


# The read model's per-recipe tables, children after `recipes` (ADR-0028
# rule 2a). The sync writes them for every recipe; the publisher for the
# recipes it publishes, through publish_changeset().
RECIPE_CHILD_TABLES = (
    "recipe_ingredients",
    "recipe_pairings",
    "recipe_search_names",
    "recipe_steps",
)


def recipe_rows(
    recipes: Sequence[Recipe], content: Mapping[UUID, RecipeContent]
) -> dict[str, list[dict[str, Any]]]:
    """The read-model rows of these recipes, table by table."""
    return {
        "recipes": [
            {
                "id": recipe.id,
                "name": recipe.name,
                "prep_minutes": recipe.prep_minutes,
                "cook_minutes": recipe.cook_minutes,
                # Derived, so recomputed on every run (ADR-0005 rule 3).
                "diet": recipe.diet.value,
                "all_staples": recipe.all_staples,
                "core_weight": sum(match_weight(i) for i in recipe.ingredients),
                **_wait_columns(recipe),
                **_content_columns(content.get(recipe.id)),
                **_tag_columns(recipe),
                **_nutrition_columns(recipe),
            }
            for recipe in recipes
        ],
        "recipe_ingredients": [
            {
                "recipe_id": recipe.id,
                "position": position,
                "ingredient_id": item.id,
                "weight": match_weight(item),
                **_amount_columns(content.get(recipe.id), position),
            }
            for recipe in recipes
            for position, item in enumerate(recipe.ingredients)
        ],
        "recipe_pairings": [
            {"recipe_id": recipe.id, "position": position, "paired_recipe_id": paired}
            for recipe in recipes
            for position, paired in enumerate(recipe.tags.pairs_with)
        ],
        "recipe_search_names": [
            {"recipe_id": recipe.id, "position": position, "text": text}
            for recipe in recipes
            for position, text in enumerate(search_names(recipe))
            if text
        ],
        "recipe_steps": [
            {"recipe_id": recipe.id, "position": position, "text": step}
            for recipe in recipes
            if (found := content.get(recipe.id)) is not None
            for position, step in enumerate(found.steps)
        ],
    }


def _wait_columns(recipe: Recipe) -> dict[str, Any]:
    wait = recipe.plan_ahead
    return {
        "wait_minutes": wait.wait_minutes if wait else None,
        "wait_note": wait.note if wait else None,
    }


def _tag_columns(recipe: Recipe) -> dict[str, Any]:
    tags = recipe.tags
    return {
        "cuisine": tags.cuisine.value if tags.cuisine else None,
        "courses": [course.value for course in tags.courses],
        "moods": [mood.value for mood in tags.moods],
        "weather": [weather.value for weather in tags.weather],
        "also_known_as": list(tags.also_known_as),
        # Derived, so recomputed on every run (ADR-0012 rule 2).
        "allergens": [allergen.value for allergen in recipe.allergens],
        "jain": recipe.jain,
    }


def _nutrition_columns(recipe: Recipe) -> dict[str, Any]:
    """Derived from the data files, so recomputed on every run (ADR-0020 rule 5).

    Written from the computed facts, never by comparing a recipe's lines with
    what is stored: a line's `nutrients` variant takes no part in comparing
    amounts, so a diff would miss a change to it.
    """
    facts = recipe.nutrition
    return {
        "kcal": facts.kcal if facts else None,
        **{
            name: Decimal(str(getattr(facts, name))) if facts else None
            for name in NUTRIENT_GRAMS
        },
        "nutrition_badges": [badge.value for badge in facts.badges] if facts else [],
        "iron_rich": facts.iron_rich if facts else False,
    }


def _content_columns(content: RecipeContent | None) -> dict[str, Any]:
    image = content.image if content else None
    return {
        "serves": content.serves if content else None,
        "image_version": image.version if image else None,
        "image_sizes": list(image.sizes) if image else None,
        "image_alt": image.alt if image else None,
    }


def _amount_columns(content: RecipeContent | None, position: int) -> dict[str, Any]:
    amount: Amount | None = content.amounts[position] if content else None
    return {
        "amount": Decimal(str(amount.value)) if amount else None,
        "unit": amount.unit.value if amount else None,
    }


async def _refuse_deletions(
    connection: AsyncConnection,
    catalog: IngredientCatalog,
    recipes: Sequence[Recipe],
) -> None:
    """Ids are published and append-only (ADR-0001 rule 2): retire, never delete."""
    problems: list[str] = []
    for table, label, wanted in (
        (tables.categories, "category", set(catalog.categories)),
        (tables.ingredients, "ingredient", set(catalog.by_id)),
        (tables.recipes, "recipe", {recipe.id for recipe in recipes}),
    ):
        stored = set(await connection.scalars(select(table.c.id)))
        problems.extend(
            f"{label} {str(missing)!r} is in the database but not in the files; "
            "retire it instead of deleting it"
            for missing in sorted(stored - wanted, key=str)
        )
    if problems:
        raise SyncError(problems)


async def _upsert(
    connection: AsyncConnection,
    table: Table,
    rows: list[dict[str, Any]],
    *,
    key: str = "id",
) -> None:
    if not rows:
        return
    statement = insert(table)
    await connection.execute(
        statement.on_conflict_do_update(
            index_elements=[key],
            set_={name: statement.excluded[name] for name in rows[0] if name != key},
        ),
        rows,
    )


async def _replace(
    connection: AsyncConnection, table: Table, rows: Iterable[dict[str, Any]]
) -> None:
    """Child rows have no ids of their own, so the sync rewrites them all."""
    await connection.execute(delete(table))
    rows = list(rows)
    if rows:
        await connection.execute(insert(table), rows)
