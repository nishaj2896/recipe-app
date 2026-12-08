"""The checked-in nutrition files cover every recipe (ADR-0020 rule 4)."""

import tomllib
import warnings

import pytest

from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.food_rules import LIGHTER_CARBS_BELOW_G
from recipe_app.domain.nutrition import (
    NutritionTables,
    iron_mg,
    is_iron_rich,
    missing_data,
    needs_data,
    nutrition_facts,
)
from recipe_app.domain.nutrition_facts import Badge, NutritionFacts
from recipe_app.infra.data import load_nutrition
from tests.domain.factories import DATA_DIR

MAX_KCAL = 1500


@pytest.fixture(scope="module")
def tables() -> NutritionTables:
    return load_nutrition(DATA_DIR)


@pytest.fixture(scope="module")
def facts(seed_book: RecipeBook, tables: NutritionTables) -> dict[str, NutritionFacts]:
    return {
        recipe.name: nutrition_facts(
            recipe.ingredients,
            seed_book.content[recipe.id].amounts,
            seed_book.content[recipe.id].serves,
            tables,
        )
        for recipe in seed_book.recipes
    }


def test_every_recipe_has_nutrients_and_weights(
    seed_book: RecipeBook, tables: NutritionTables
) -> None:
    problems = [
        f"{recipe.name}: {problem}"
        for recipe in seed_book.recipes
        for problem in missing_data(
            recipe.ingredients, seed_book.content[recipe.id].amounts, tables
        )
    ]
    assert problems == []


def test_every_serving_is_in_a_sane_range(facts: dict[str, NutritionFacts]) -> None:
    out_of_range = {
        name: fact.kcal for name, fact in facts.items() if not 0 < fact.kcal <= MAX_KCAL
    }
    assert out_of_range == {}


def test_entries_no_recipe_uses_only_warn(
    seed_book: RecipeBook, real_catalog: IngredientCatalog, tables: NutritionTables
) -> None:
    used = {
        amount.nutrients if amount and amount.nutrients else ingredient.id
        for recipe in seed_book.recipes
        for ingredient, amount in zip(
            recipe.ingredients, seed_book.content[recipe.id].amounts, strict=True
        )
        if needs_data(ingredient)
    }
    unused = sorted(set(tables.nutrients) - used)
    if unused:
        warnings.warn(f"nutrients no recipe counts yet: {unused}", stacklevel=1)
    # An entry is a catalog ingredient, or a variant of one.
    assert {entry.variant_of or key for key, entry in tables.nutrients.items()} <= set(
        real_catalog.by_id
    )
    assert not {
        key for key, entry in tables.nutrients.items() if entry.variant_of
    } & set(real_catalog.by_id)


# Spot-checks against what these dishes usually come to per serving, so a
# wrong mapping (raw for cooked, a can for dried beans) shows up here.
@pytest.mark.parametrize(
    ("name", "low", "high"),
    [
        ("Dal Tadka", 180, 350),
        ("Rajma", 180, 400),
        ("Chana Masala", 180, 400),
        ("Palak Paneer", 220, 450),
        ("Chicken Curry", 300, 600),
        ("Butter Chicken", 350, 650),
        ("Aloo Gobi", 100, 300),
        ("Idli", 150, 350),
        ("Kanda Poha", 180, 350),
        ("Sambar", 100, 300),
        ("Moong Dal", 150, 350),
        ("Dal Makhani", 250, 500),
        ("Chicken Biryani", 600, 1000),
        ("Masala Dosa", 400, 750),
        ("Pancakes", 200, 450),
        ("Spaghetti Bolognese", 450, 800),
        ("Hummus", 120, 300),
        ("Guacamole", 120, 300),
        ("Masala Omelette", 120, 300),
        ("Rice Kheer", 200, 400),
    ],
)
def test_known_dishes_land_where_expected(
    facts: dict[str, NutritionFacts], name: str, low: int, high: int
) -> None:
    assert low <= facts[name].kcal <= high


def test_ghee_tempered_dal_shows_more_than_the_same_dal_with_oil(
    tables: NutritionTables, seed_book: RecipeBook, real_catalog: IngredientCatalog
) -> None:
    """ADR-0020: ghee and butter count, oil never does."""
    dal = next(r for r in seed_book.recipes if r.name == "Dal Makhani")
    content = seed_book.content[dal.id]
    ids = [ingredient.id for ingredient in dal.ingredients]
    assert "ghee" in ids or "butter" in ids
    fat = "ghee" if "ghee" in ids else "butter"
    with_oil = [
        real_catalog.by_id["oil"] if ingredient.id == fat else ingredient
        for ingredient in dal.ingredients
    ]
    as_written = nutrition_facts(
        dal.ingredients, content.amounts, content.serves, tables
    )
    oil_version = nutrition_facts(with_oil, content.amounts, content.serves, tables)
    assert as_written.kcal > oil_version.kcal
    assert as_written.fat_g > oil_version.fat_g


def test_hollandaise_butter_counts_in_full(facts: dict[str, NutritionFacts]) -> None:
    """Rule 6 caps ghee for deep-frying, not butter that is eaten as a sauce."""
    eggs = facts["Eggs Benedict"]
    assert eggs.kcal >= 800
    assert Badge.HIGH_PROTEIN not in eggs.badges
    assert Badge.SOURCE_OF_PROTEIN in eggs.badges


def test_ghee_for_deep_frying_counts_only_what_is_absorbed(
    facts: dict[str, NutritionFacts],
) -> None:
    assert facts["Gulab Jamun"].kcal < 800


def test_boneless_chicken_lines_use_a_boneless_record(
    seed_book: RecipeBook, tables: NutritionTables
) -> None:
    """A recipe whose steps say boneless names the boneless variant (rule 3)."""
    unmarked = []
    for recipe in seed_book.recipes:
        content = seed_book.content[recipe.id]
        steps = " ".join(content.steps).lower()
        if "boneless" not in steps:
            continue
        for ingredient, amount in zip(recipe.ingredients, content.amounts, strict=True):
            if ingredient.id == "chicken" and amount and not amount.nutrients:
                unmarked.append(recipe.name)
    assert unmarked == []
    tikka = facts_for(seed_book, tables, "Chicken Tikka")
    assert Badge.HIGH_PROTEIN in tikka.badges


def facts_for(
    seed_book: RecipeBook, tables: NutritionTables, name: str
) -> NutritionFacts:
    recipe = next(r for r in seed_book.recipes if r.name == name)
    content = seed_book.content[recipe.id]
    return nutrition_facts(recipe.ingredients, content.amounts, content.serves, tables)


def test_every_nutrients_entry_records_iron(tables: NutritionTables) -> None:
    """Iron is recorded for every entry (rule 9), so a new dish never reads as
    iron-free for want of a number."""
    assert [
        key for key, entry in tables.nutrients.items() if entry.iron_mg is None
    ] == []


def test_every_recipe_in_the_iron_rich_file_is_iron_rich(
    seed_book: RecipeBook,
    tables: NutritionTables,
    facts: dict[str, NutritionFacts],
) -> None:
    """The file promises at least 4.2 mg of iron a serving and 1 mg per
    100 kcal (rule 9); an edit to an amount or an ingredient can't quietly
    break that."""
    raw = tomllib.loads((DATA_DIR / "recipes" / "iron-rich.toml").read_text("utf-8"))
    ids = {row["id"] for row in raw["recipe"]}
    below = {}
    for recipe in seed_book.recipes:
        if str(recipe.id) not in ids:
            continue
        content = seed_book.content[recipe.id]
        iron = iron_mg(recipe.ingredients, content.amounts, content.serves, tables)
        kcal = facts[recipe.name].kcal
        if iron is None or not is_iron_rich(iron, kcal):
            below[recipe.name] = (iron, kcal)

    assert ids
    assert below == {}


def test_every_recipe_in_the_high_protein_file_earns_the_high_protein_badge(
    seed_book: RecipeBook, facts: dict[str, NutritionFacts]
) -> None:
    """The file promises dishes that earn the "High protein" badge (rules 6
    and 7); an edit to an amount or an ingredient can't quietly break that."""
    raw = tomllib.loads((DATA_DIR / "recipes" / "high-protein.toml").read_text("utf-8"))
    ids = {row["id"] for row in raw["recipe"]}
    misses = {}
    for recipe in seed_book.recipes:
        if str(recipe.id) not in ids:
            continue
        found = facts[recipe.name]
        if Badge.HIGH_PROTEIN not in found.badges:
            misses[recipe.name] = (found.protein_g, found.kcal, found.badges)

    assert ids
    assert misses == {}


def test_every_recipe_in_the_balanced_carbs_file_is_lighter_on_carbs(
    seed_book: RecipeBook, facts: dict[str, NutritionFacts]
) -> None:
    """The file promises dishes the "Lighter on carbs" rule shows, each at
    least a source of protein; an edit to an amount can't quietly break that."""
    raw = tomllib.loads(
        (DATA_DIR / "recipes" / "balanced-carbs.toml").read_text("utf-8")
    )
    ids = {row["id"] for row in raw["recipe"]}
    protein = {Badge.HIGH_PROTEIN, Badge.SOURCE_OF_PROTEIN}
    misses = {}
    for recipe in seed_book.recipes:
        if str(recipe.id) not in ids:
            continue
        found = facts[recipe.name]
        if found.carbs_g >= LIGHTER_CARBS_BELOW_G or not protein & set(found.badges):
            misses[recipe.name] = (found.carbs_g, found.badges)

    assert ids
    assert misses == {}
