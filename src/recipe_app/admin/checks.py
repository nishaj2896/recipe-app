"""The check a changeset gets when it is submitted (ADR-0028 rule 3).

Three parts, the same ones CI runs on a recipe pull request today:

1. The loader, on each draft alone and then on the whole book with every
   draft in place of its published version, so name clashes and pairings to
   recipes that don't exist show up as they would at startup.
2. The content rules (ADR-0026 rule 5), on each draft.
3. The food-safety diff (ADR-0026 rule 1): each draft's food-rule answers
   against the version it was edited from. A looser answer is a line a
   reviewer must tick.

A changeset with ingredient versions gets the stricter check of rule 3 as
well: the catalog with the changeset applied must load, and every recipe that
uses a changed ingredient is read twice, with the live catalog and with the
new one. Each one whose answers move is listed with the ingredients that
moved it; a looser answer there is a line to tick like any other, and a
content rule it now breaks fails the check. Nutrition changes are listed too,
because the publisher rewrites every one of those recipes (rule 2a).

The report is plain JSON, stored on the changeset. `checked_hash` names
exactly what was checked, so a later edit makes the report stale, and
`looser_digest` folds that hash into the looser lines, so a later edit also
clears every tick (rule 3). This check is the writer's preview and the
reviewer's evidence; from phase 3a the publisher runs it again itself.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from recipe_app.admin.answers import answers_of, compare_answers, parse_alone
from recipe_app.domain.book import RecipeBook, parse_recipe_book
from recipe_app.domain.catalog import CatalogError, IngredientCatalog, parse_catalog
from recipe_app.domain.content_rules import recipe_problems
from recipe_app.domain.nutrition import (
    NutritionError,
    NutritionTables,
    parse_nutrition,
    with_nutrition,
)
from recipe_app.domain.recipe import Recipe, RecipeError
from recipe_app.infra.canonical_toml import CanonicalError, format_recipe_file
from recipe_app.infra.documents import (
    CATALOG_FILE,
    NUTRIENTS_FILE,
    WEIGHTS_FILE,
    Documents,
    IngredientDocument,
    export_files,
)

# Bumped when the report's shape or the rules behind it change, so a stored
# report from older code counts as stale.
REPORT_VERSION = 1


@dataclass(frozen=True, slots=True)
class Draft:
    recipe_id: str
    version: int
    sha256: str
    document: Mapping[str, Any]
    # The published version it was edited from.
    based_on_sha256: str
    based_on_document: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class IngredientDraft:
    ingredient_id: str
    version: int
    sha256: str
    # {"ingredient": {...}, "nutrients": [...], "weights": [...]}, as stored.
    document: Mapping[str, Any]
    based_on_sha256: str
    based_on_document: Mapping[str, Any]


# The per-serving numbers the report compares for a recipe an ingredient
# change reaches.
NUTRITION_FIELDS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g")


@dataclass(frozen=True, slots=True)
class Checked:
    report: dict[str, Any]
    checked_hash: str
    looser_digest: str
    # Every draft loads, breaks no content rule, and the book loads.
    passed: bool


def checked_hash(
    drafts: Sequence[Draft],
    catalog_hash: str,
    ingredient_drafts: Sequence[IngredientDraft] = (),
) -> str:
    """What a report is about: each draft and the version it replaces, and the
    catalog the answers came from.

    It leaves out the nutrition tables (they change only with the catalog,
    whose hash is in) and the rest of the book: a recipe published elsewhere
    can still make the whole-book check stale. The publisher runs every check
    again before publishing (phase 3a), so neither can let a change through.
    """
    about: dict[str, Any] = {
        "report_version": REPORT_VERSION,
        "catalog": catalog_hash,
        "drafts": sorted(
            [d.recipe_id, d.version, d.sha256, d.based_on_sha256] for d in drafts
        ),
    }
    if ingredient_drafts:
        # Only then, so a recipe-only report keeps the hash it always had.
        about["ingredients"] = sorted(
            [d.ingredient_id, d.version, d.sha256, d.based_on_sha256]
            for d in ingredient_drafts
        )
    return _sha256(about)


def check_changeset(
    drafts: Sequence[Draft],
    published: Documents,
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
    catalog_hash: str,
    ingredient_drafts: Sequence[IngredientDraft] = (),
) -> Checked:
    """`catalog` and `nutrition` are the live ones, read from `published`."""
    about = checked_hash(drafts, catalog_hash, ingredient_drafts)
    if ingredient_drafts:
        return _check_with_ingredients(
            drafts, published, catalog, nutrition, ingredient_drafts, about
        )
    recipes = [check_draft(draft, catalog, nutrition) for draft in drafts]
    # A draft that doesn't load alone would only repeat its own error here.
    book_problems = (
        _check_book(drafts, published, catalog)
        if all(entry["load_error"] is None for entry in recipes)
        else ["the whole book is checked once every draft loads"]
    )
    looser_lines = sorted(
        f"{entry['id']}:{line}" for entry in recipes for line in entry["looser"]
    )
    passed = not book_problems and all(
        entry["load_error"] is None and not entry["problems"] for entry in recipes
    )
    report = {
        "report_version": REPORT_VERSION,
        "passed": passed,
        "book_problems": book_problems,
        "recipes": recipes,
        "looser_lines": looser_lines,
    }
    return Checked(
        report=report,
        checked_hash=about,
        looser_digest=_sha256({"checked": about, "looser": looser_lines}),
        passed=passed,
    )


def with_ingredients(
    published: Documents, ingredient_drafts: Sequence[IngredientDraft]
) -> Documents:
    """The published documents with each ingredient draft in place of its
    published version: the catalog the changeset would publish."""
    by_id = {d.ingredient_id: d.document for d in ingredient_drafts}
    return replace(
        published,
        ingredients=[
            IngredientDocument(item.id, item.position, by_id[item.id])
            if item.id in by_id
            else item
            for item in published.ingredients
        ],
    )


def catalog_of(documents: Documents) -> tuple[IngredientCatalog, NutritionTables]:
    """The catalog and nutrition tables these documents make, read by the
    app's own loaders from the files they export.

    Raises CatalogError or NutritionError when they don't load, and
    CanonicalError when a document can't be written as a file.
    """
    files = export_files(replace(documents, recipes=[]))
    catalog = parse_catalog(files[CATALOG_FILE].encode("utf-8"))
    nutrition = parse_nutrition(
        files[NUTRIENTS_FILE].encode("utf-8"), files[WEIGHTS_FILE].encode("utf-8")
    )
    return catalog, nutrition


def reached_recipes(
    book: RecipeBook, ingredient_ids: set[str], drafts: Sequence[Draft] = ()
) -> list[Recipe]:
    """The recipes whose read-model rows an ingredient publish rewrites: every
    recipe in the live book that uses a changed ingredient, and the
    changeset's own recipes. publish_changeset() works out the same set."""
    own = {draft.recipe_id for draft in drafts}
    return [
        recipe
        for recipe in book.recipes
        if str(recipe.id) in own
        or any(item.id in ingredient_ids for item in recipe.ingredients)
    ]


def _check_with_ingredients(
    drafts: Sequence[Draft],
    published: Documents,
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
    ingredient_drafts: Sequence[IngredientDraft],
    about: str,
) -> Checked:
    changed = {d.ingredient_id for d in ingredient_drafts}
    ingredients = [_ingredient_entry(d, published) for d in ingredient_drafts]
    catalog_problems: list[str] = []
    new_documents = with_ingredients(published, ingredient_drafts)
    new: tuple[IngredientCatalog, NutritionTables] | None = None
    try:
        new = catalog_of(new_documents)
    except (CatalogError, NutritionError) as error:
        catalog_problems = list(error.problems)
    except CanonicalError as error:
        catalog_problems = [str(error)]

    recipes: list[dict[str, Any]] = []
    affected: list[dict[str, Any]] = []
    book_problems: list[str] = []
    if new is None:
        book_problems = ["the recipes are checked once the new catalog loads"]
    else:
        new_catalog, new_nutrition = new
        recipes = [
            check_draft(draft, new_catalog, new_nutrition, catalog, nutrition)
            for draft in drafts
        ]
        if not all(entry["load_error"] is None for entry in recipes):
            book_problems = ["the whole book is checked once every draft loads"]
        else:
            book_problems, affected = _affected(
                drafts, published, new_documents, (catalog, nutrition), new, changed
            )
    by_ingredient: dict[str, int] = {}
    for entry in affected:
        for ingredient_id in entry["ingredients"]:
            by_ingredient[ingredient_id] = by_ingredient.get(ingredient_id, 0) + 1
    for entry in ingredients:
        entry["recipes"] = by_ingredient.get(entry["id"], 0)

    looser_lines = sorted(
        [f"{entry['id']}:{line}" for entry in recipes for line in entry["looser"]]
        + [f"{entry['id']}:{line}" for entry in affected for line in entry["looser"]]
    )
    passed = (
        not catalog_problems
        and not book_problems
        and all(not entry["problems"] and not entry["clashes"] for entry in ingredients)
        and all(
            entry["load_error"] is None and not entry["problems"] for entry in recipes
        )
        and all(not entry["problems"] for entry in affected)
    )
    report = {
        "report_version": REPORT_VERSION,
        "passed": passed,
        "book_problems": book_problems,
        "recipes": recipes,
        "looser_lines": looser_lines,
        "catalog_problems": catalog_problems,
        "ingredients": ingredients,
        "affected": affected,
    }
    return Checked(
        report=report,
        checked_hash=about,
        looser_digest=_sha256({"checked": about, "looser": looser_lines}),
        passed=passed,
    )


def ingredient_impact(
    draft: IngredientDraft,
    published: Documents,
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
) -> dict[str, Any]:
    """The editor's "What this changes" panel, as you type: the new catalog
    must load, then each recipe that uses the ingredient is read alone with
    the live and the new catalog. Quicker than the changeset check, which
    also reads the whole book and the content rules; submit runs that."""
    entry = _ingredient_entry(draft, published)
    try:
        new_catalog, new_nutrition = catalog_of(with_ingredients(published, [draft]))
    except (CatalogError, NutritionError) as error:
        return entry | {"catalog_problems": list(error.problems), "affected": []}
    except CanonicalError as error:
        return entry | {"catalog_problems": [str(error)], "affected": []}
    users = [
        item.document
        for item in published.recipes
        if any(
            line.get("id") == draft.ingredient_id
            for line in item.document.get("ingredients", [])
        )
    ]
    affected = []
    try:
        pairs = list(
            zip(
                _read_together(users, catalog, nutrition),
                _read_together(users, new_catalog, new_nutrition),
                strict=True,
            )
        )
    except (CanonicalError, RecipeError, NutritionError) as error:
        message = str(error)
        return entry | {"catalog_problems": [], "affected": [], "load_error": message}
    for was, now in pairs:
        change = compare_answers(answers_of(was), answers_of(now))
        numbers = _nutrition_change(was, now)
        if change.looser or change.stricter or change.notes or numbers:
            affected.append(
                {
                    "id": str(now.id),
                    "name": now.name,
                    "looser": change.looser,
                    "stricter": change.stricter,
                    "notes": change.notes,
                    "nutrition": numbers,
                }
            )
    affected.sort(key=lambda e: (not e["looser"], e["name"]))
    return entry | {"catalog_problems": [], "affected": affected, "recipes": len(users)}


def _read_together(
    documents: Sequence[Mapping[str, Any]],
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
) -> list[Recipe]:
    """These recipe documents read by the app's own loader in one go, without
    their pairings (which name recipes outside the set), in the same order."""
    if not documents:
        return []
    alone = [{k: v for k, v in d.items() if k != "pairs_with"} for d in documents]
    text = format_recipe_file(alone, {})
    book = with_nutrition(
        parse_recipe_book([("preview.toml", text.encode("utf-8"))], catalog), nutrition
    )
    by_id = {str(r.id): r for r in book.recipes}
    return [by_id[str(d["id"])] for d in documents]


def _ingredient_entry(draft: IngredientDraft, published: Documents) -> dict[str, Any]:
    row = draft.document.get("ingredient", {})
    problems: list[str] = []
    if row.get("id") != draft.ingredient_id:
        problems.append("an ingredient's id can't change")
    if draft.ingredient_id not in {item.id for item in published.ingredients}:
        problems.append(f"ingredient {draft.ingredient_id!r} is not in the catalog")
    return {
        "id": draft.ingredient_id,
        "version": draft.version,
        "name": str(row.get("name", "")),
        "retired": bool(row.get("retired")),
        "problems": problems,
        "clashes": _clashes(draft, published),
        "recipes": 0,
    }


def _words(row: Mapping[str, Any]) -> set[str]:
    """The name and search terms a pantry search matches, as it compares them."""
    return {
        " ".join(str(word).lower().split())
        for word in [row.get("name", ""), *row.get("search_terms", [])]
    } - {""}


def _clashes(draft: IngredientDraft, published: Documents) -> list[str]:
    """Each name or search term the draft adds that another live ingredient
    already answers to. The check refuses these: a term finds one ingredient.
    Only words the draft adds count, so the few pairs that already share a
    word (basil and dried basil) can still be edited."""
    added = _words(draft.document.get("ingredient", {})) - _words(
        draft.based_on_document.get("ingredient", {})
    )
    found: list[str] = []
    for item in published.ingredients:
        if item.id == draft.ingredient_id:
            continue
        row = item.document["ingredient"]
        if row.get("retired"):
            continue
        found.extend(
            f"{word!r} also finds {row.get('name', item.id)}"
            for word in sorted(added & _words(row))
        )
    return sorted(found)


def _affected(
    drafts: Sequence[Draft],
    published: Documents,
    new_documents: Documents,
    old: tuple[IngredientCatalog, NutritionTables],
    new: tuple[IngredientCatalog, NutritionTables],
    changed: set[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Every live recipe that uses a changed ingredient, not in the changeset,
    read with the live catalog and with the new one."""
    try:
        before = with_nutrition(book_with((), published, old[0]), old[1])
    except (CanonicalError, RecipeError, NutritionError) as error:
        return [f"the live book doesn't load: {error}"], []
    retired = {
        item.id for item in new[0].by_id.values() if item.retired and item.id in changed
    }
    still_used = sorted(
        f"{recipe.name} still uses retired ingredient {item.id!r}"
        for recipe in before.recipes
        for item in recipe.ingredients
        if item.id in retired
    )
    if still_used:
        return still_used, []
    try:
        after = with_nutrition(book_with(drafts, new_documents, new[0]), new[1])
    except CanonicalError as error:
        return [str(error)], []
    except (RecipeError, NutritionError) as error:
        return list(error.problems), []

    own = {draft.recipe_id for draft in drafts}
    old_by_id = {recipe.id: recipe for recipe in before.recipes}
    entries = []
    for recipe in after.recipes:
        uses = sorted({item.id for item in recipe.ingredients} & changed)
        if not uses or str(recipe.id) in own:
            continue
        was = old_by_id[recipe.id]
        change = compare_answers(answers_of(was), answers_of(recipe))
        problems = [
            {"rule": p.rule, "message": p.message}
            for p in recipe_problems(recipe, after.content[recipe.id], new[1].weights)
        ]
        numbers = _nutrition_change(was, recipe)
        if not (
            change.looser or change.stricter or change.notes or problems or numbers
        ):
            continue
        entries.append(
            {
                "id": str(recipe.id),
                "name": recipe.name,
                "ingredients": uses,
                "looser": change.looser,
                "stricter": change.stricter,
                "notes": change.notes,
                "problems": problems,
                "nutrition": numbers,
            }
        )
    entries.sort(key=lambda entry: (not entry["looser"], entry["name"]))
    return [], entries


def _nutrition_change(before: Recipe, after: Recipe) -> dict[str, list[Any]]:
    """Each per-serving number that moves, as [before, after]."""
    old, new = before.nutrition, after.nutrition
    if old is None and new is None:
        return {}
    return {
        name: [getattr(old, name) if old else None, getattr(new, name) if new else None]
        for name in NUTRITION_FIELDS
        if (getattr(old, name) if old else None)
        != (getattr(new, name) if new else None)
    }


def check_draft(
    draft: Draft,
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
    before_catalog: IngredientCatalog | None = None,
    before_nutrition: NutritionTables | None = None,
) -> dict[str, Any]:
    """The draft read with `catalog`, and the version it was edited from read
    with `before_catalog` (the live catalog when the changeset changes it)."""
    entry: dict[str, Any] = {
        "id": draft.recipe_id,
        "version": draft.version,
        "name": str(draft.document.get("name", "")),
        "load_error": None,
        "problems": [],
        "looser": [],
        "stricter": [],
        "notes": [],
    }
    try:
        recipe, content = parse_alone(draft.document, catalog, nutrition)
    except (RecipeError, NutritionError) as error:
        entry["load_error"] = "; ".join(error.problems)
        return entry
    entry["problems"] = [
        {"rule": p.rule, "message": p.message}
        for p in recipe_problems(recipe, content, nutrition.weights)
    ]
    try:
        before = answers_of(
            parse_alone(
                draft.based_on_document,
                before_catalog or catalog,
                before_nutrition or nutrition,
            )[0]
        )
    except (RecipeError, NutritionError) as error:
        # The published version no longer reads against today's catalog, so
        # nothing can be compared: every answer counts as looser until a
        # reviewer has looked.
        entry["looser"] = [f"published version no longer loads: {error.problems[0]}"]
        return entry
    change = compare_answers(before, answers_of(recipe))
    entry["looser"], entry["stricter"], entry["notes"] = (
        change.looser,
        change.stricter,
        change.notes,
    )
    return entry


def _check_book(
    drafts: Sequence[Draft], published: Documents, catalog: IngredientCatalog
) -> list[str]:
    """What the loader says about the whole book with the drafts in place."""
    missing = sorted(
        {draft.recipe_id for draft in drafts} - {item.id for item in published.recipes}
    )
    if missing:
        # Phase 2 edits published recipes only; a new recipe comes later.
        return [
            f"recipe {recipe_id} is not a published recipe" for recipe_id in missing
        ]
    try:
        book_with(drafts, published, catalog)
    except CanonicalError as error:
        return [str(error)]
    except RecipeError as error:
        return error.problems
    return []


def book_with(
    drafts: Sequence[Draft], published: Documents, catalog: IngredientCatalog
) -> RecipeBook:
    """The whole book, read by the app's own loader, with each draft in place
    of its published version: what `db sync` would load from the files.

    Raises CanonicalError or RecipeError when it doesn't load.
    """
    by_id = {draft.recipe_id: draft.document for draft in drafts}
    recipes = [
        replace(item, document=by_id[item.id]) if item.id in by_id else item
        for item in published.recipes
    ]
    files = export_files(replace(published, recipes=recipes))
    return parse_recipe_book(
        [
            (path, text.encode("utf-8"))
            for path, text in sorted(files.items())
            if path.startswith("recipes/")
        ],
        catalog,
    )


def _sha256(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
