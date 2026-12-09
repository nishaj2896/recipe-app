"""The food-rule answers for one recipe document, and what a change does to them.

The same answers and the same looser/stricter sorting as the CI food-safety
diff (scripts/safety_diff.py, ADR-0026 rule 1); tests/admin/test_answers.py
fails if the two ever disagree. Answers come from the app's own parser, with
the catalog and nutrition of the published state, so the admin shows what
the app would answer for that version today.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from recipe_app.domain import food_rules
from recipe_app.domain.book import parse_recipe_book
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.content import RecipeContent
from recipe_app.domain.nutrition import NutritionTables, with_nutrition
from recipe_app.domain.recipe import Recipe
from recipe_app.domain.tags import Allergen
from recipe_app.infra.canonical_toml import format_recipe_file

DIET_RANK = {"vegan": 0, "vegetarian": 1, "egg": 2, "non_veg": 3}
DIET_WORD = {
    "vegan": "vegan",
    "vegetarian": "vegetarian",
    "egg": "egg",
    "non_veg": "non-veg",
}
_GLUTEN = frozenset({Allergen.GLUTEN})


def parse_alone(
    document: Mapping[str, Any], catalog: IngredientCatalog, nutrition: NutritionTables
) -> tuple[Recipe, RecipeContent]:
    """One recipe document read by the app's own loader, as if it were the only
    recipe. Raises RecipeError or NutritionError when it isn't valid against
    this catalog.
    """
    # Pairings name other recipes; they don't change an answer, and checking
    # them needs the whole book (checks.py does that part).
    alone = {key: value for key, value in document.items() if key != "pairs_with"}
    text = format_recipe_file([alone], {})
    book = with_nutrition(
        parse_recipe_book([("version.toml", text.encode("utf-8"))], catalog), nutrition
    )
    recipe = book.recipes[0]
    return recipe, book.content[recipe.id]


def recipe_answers(
    document: Mapping[str, Any], catalog: IngredientCatalog, nutrition: NutritionTables
) -> dict[str, Any]:
    """The answers CI's food-safety snapshot records for a recipe.

    Raises RecipeError or NutritionError when the document isn't a valid
    recipe against this catalog.
    """
    return answers_of(parse_alone(document, catalog, nutrition)[0])


def answers_of(recipe: Recipe) -> dict[str, Any]:
    """The food-rule answers of a recipe the loader already read."""
    facts = recipe.nutrition
    return {
        "name": recipe.name,
        "diet": str(recipe.diet),
        "allergens": sorted(str(a) for a in recipe.allergens),
        "gluten_free": Allergen.GLUTEN not in recipe.allergens_for(_GLUTEN),
        "jain": recipe.jain,
        "halal": not any(i.id in food_rules.NOT_HALAL_IDS for i in recipe.ingredients),
        "onion_garlic": any(
            i.id in food_rules.ONION_GARLIC_IDS for i in recipe.ingredients
        ),
        "badges": sorted(str(b) for b in facts.badges) if facts else [],
        "iron_rich": bool(facts and facts.iron_rich),
        "photo": recipe.image.version if recipe.image else None,
    }


@dataclass
class SafetyChange:
    looser: list[str] = field(default_factory=list)
    stricter: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def compare_answers(old: Mapping[str, Any], new: Mapping[str, Any]) -> SafetyChange:
    """Looser = shown to more people with a food rule; a person must confirm it."""
    change = SafetyChange()
    before, after = old["diet"], new["diet"]
    if DIET_RANK[after] < DIET_RANK[before]:
        change.looser.append(f"now {DIET_WORD[after]} (was {DIET_WORD[before]})")
    elif DIET_RANK[after] > DIET_RANK[before]:
        change.stricter.append(f"now {DIET_WORD[after]} (was {DIET_WORD[before]})")
    lost = sorted(set(old["allergens"]) - set(new["allergens"]))
    gained = sorted(set(new["allergens"]) - set(old["allergens"]))
    if lost:
        change.looser.append("no longer lists " + ", ".join(lost))
    if gained:
        change.stricter.append("now lists " + ", ".join(gained))
    for key, yes, no in (
        ("jain", "now Jain", "no longer Jain"),
        ("halal", "now halal", "no longer halal"),
    ):
        if new[key] and not old[key]:
            change.looser.append(yes)
        elif old[key] and not new[key]:
            change.stricter.append(no)
    if old["onion_garlic"] and not new["onion_garlic"]:
        change.looser.append("no longer has onion or garlic")
    elif new["onion_garlic"] and not old["onion_garlic"]:
        change.stricter.append("now has onion or garlic")
    if new["gluten_free"] and not old["gluten_free"]:
        change.looser.append("now gluten-free")
    elif old["gluten_free"] and not new["gluten_free"]:
        change.stricter.append("no longer gluten-free")
    for badge in sorted(set(new["badges"]) - set(old["badges"])):
        change.notes.append(f"gains the {badge} badge")
    for badge in sorted(set(old["badges"]) - set(new["badges"])):
        change.notes.append(f"loses the {badge} badge")
    if new["iron_rich"] != old["iron_rich"]:
        change.notes.append(
            "now iron-rich" if new["iron_rich"] else "no longer iron-rich"
        )
    if new["photo"] != old["photo"]:
        if old["photo"] is None:
            change.notes.append("photo added")
        elif new["photo"] is None:
            change.notes.append("photo removed")
        else:
            change.notes.append("photo replaced")
    return change
