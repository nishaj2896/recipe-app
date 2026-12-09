"""The check a changeset gets when it is submitted (ADR-0028 rule 3).

Three parts, the same ones CI runs on a recipe pull request today:

1. The loader, on each draft alone and then on the whole book with every
   draft in place of its published version, so name clashes and pairings to
   recipes that don't exist show up as they would at startup.
2. The content rules (ADR-0026 rule 5), on each draft.
3. The food-safety diff (ADR-0026 rule 1): each draft's food-rule answers
   against the version it was edited from. A looser answer is a line a
   reviewer must tick.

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
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.content_rules import recipe_problems
from recipe_app.domain.nutrition import NutritionError, NutritionTables
from recipe_app.domain.recipe import RecipeError
from recipe_app.infra.canonical_toml import CanonicalError
from recipe_app.infra.documents import Documents, export_files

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
class Checked:
    report: dict[str, Any]
    checked_hash: str
    looser_digest: str
    # Every draft loads, breaks no content rule, and the book loads.
    passed: bool


def checked_hash(drafts: Sequence[Draft], catalog_hash: str) -> str:
    """What a report is about: each draft and the version it replaces, and the
    catalog the answers came from.

    It leaves out the nutrition tables (they change only with the catalog,
    whose hash is in) and the rest of the book: a recipe published elsewhere
    can still make the whole-book check stale. The publisher runs every check
    again before publishing (phase 3a), so neither can let a change through.
    """
    return _sha256(
        {
            "report_version": REPORT_VERSION,
            "catalog": catalog_hash,
            "drafts": sorted(
                [d.recipe_id, d.version, d.sha256, d.based_on_sha256] for d in drafts
            ),
        }
    )


def check_changeset(
    drafts: Sequence[Draft],
    published: Documents,
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
    catalog_hash: str,
) -> Checked:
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
    about = checked_hash(drafts, catalog_hash)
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


def check_draft(
    draft: Draft, catalog: IngredientCatalog, nutrition: NutritionTables
) -> dict[str, Any]:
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
        before = answers_of(parse_alone(draft.based_on_document, catalog, nutrition)[0])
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
