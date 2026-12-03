"""The checked-in nutrition files cover every recipe (ADR-0020 rule 4)."""

import warnings

import pytest

from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.nutrition import (
    NutritionFacts,
    NutritionTables,
    missing_data,
    needs_data,
    nutrition_facts,
)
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
        ingredient.id
        for recipe in seed_book.recipes
        for ingredient in recipe.ingredients
        if needs_data(ingredient)
    }
    unused = sorted(set(tables.nutrients) - used)
    if unused:
        warnings.warn(f"nutrients no recipe counts yet: {unused}", stacklevel=1)
    assert set(tables.nutrients) <= set(real_catalog.by_id)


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
