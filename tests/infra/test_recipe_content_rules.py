"""Every recipe passes the content rules (ADR-0026 rule 5).

The rules live in recipe_app.domain.content_rules, so the admin runs the same
ones on a draft (ADR-0028 rule 3). Here each rule runs over the whole book,
and the rules themselves are checked against examples.
"""

import re
from collections.abc import Callable
from dataclasses import replace

import pytest

from recipe_app.domain import content_rules as rules
from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.content_rules import Problem
from recipe_app.domain.nutrition import NutritionTables
from recipe_app.domain.recipe import Recipe
from recipe_app.infra.data import load_nutrition
from tests.domain.factories import DATA_DIR


@pytest.fixture(scope="module")
def tables() -> NutritionTables:
    return load_nutrition(DATA_DIR)


def broken(book: RecipeBook, rule: Callable[[Recipe], list[Problem]]) -> list[str]:
    return [
        f"{recipe.name}: {problem.message}"
        for recipe in book.recipes
        for problem in rule(recipe)
    ]


def test_every_dish_uses_what_its_name_promises(seed_book: RecipeBook) -> None:
    assert broken(seed_book, rules.named_for) == []


def test_no_serving_takes_a_spoonful_of_something_strong(
    seed_book: RecipeBook,
) -> None:
    assert broken(seed_book, lambda r: rules.strong(r, seed_book.content[r.id])) == []


def test_no_serving_holds_an_impossible_weight(
    seed_book: RecipeBook, tables: NutritionTables
) -> None:
    assert (
        broken(
            seed_book,
            lambda r: rules.impossible_weight(
                r, seed_book.content[r.id], tables.weights
            ),
        )
        == []
    )


def test_a_pan_of_fat_is_only_there_to_fry_in(
    seed_book: RecipeBook, tables: NutritionTables
) -> None:
    assert (
        broken(
            seed_book,
            lambda r: rules.pan_of_fat(r, seed_book.content[r.id], tables.weights),
        )
        == []
    )


def test_the_steps_fit_the_time_shown(seed_book: RecipeBook) -> None:
    assert (
        broken(seed_book, lambda r: rules.steps_fit_time(r, seed_book.content[r.id]))
        == []
    )


def test_every_recipe_serves_1_to_12(seed_book: RecipeBook) -> None:
    assert (
        broken(seed_book, lambda r: rules.serves_household(seed_book.content[r.id]))
        == []
    )


def test_raw_poultry_has_a_cooked_through_cue(seed_book: RecipeBook) -> None:
    assert (
        broken(seed_book, lambda r: rules.poultry_cue(r, seed_book.content[r.id])) == []
    )


def test_every_ingredient_is_used_in_a_step(seed_book: RecipeBook) -> None:
    assert (
        broken(
            seed_book, lambda r: rules.unused_ingredients(r, seed_book.content[r.id])
        )
        == []
    )


def test_recipe_problems_runs_every_rule(
    seed_book: RecipeBook, tables: NutritionTables
) -> None:
    """The admin's single entry point finds nothing the rules above don't."""
    assert (
        broken(
            seed_book,
            lambda r: rules.recipe_problems(r, seed_book.content[r.id], tables.weights),
        )
        == []
    )


def test_every_poultry_id_is_listed_as_raw_poultry(
    real_catalog: IngredientCatalog,
) -> None:
    poultry = {
        item.id
        for item in real_catalog.by_id.values()
        if item.category == "meat-and-poultry"
        and rules.POULTRY_WORDS.search(
            f"{item.id.replace('-', ' ')} {item.name.lower()}"
        )
    }
    assert sorted(poultry ^ rules.RAW_POULTRY) == []


@pytest.mark.parametrize(
    ("step", "cued"),
    [
        ("Simmer for 20 minutes, until cooked through with no pink inside.", True),
        ("Roast for 80 minutes, until the juices at the thigh run clear.", True),
        ("Fry until the thickest part reads 75°C on a thermometer.", True),
        ("Cook for 5 minutes, breaking it up, until no pink remains.", True),
        ("Simmer for 40 minutes, until the leg moves easily at the joint.", False),
        ("Cover and cook for 25 minutes, until the chicken is tender.", False),
        ("Rinse the rice until the water runs clear.", False),
        ("Heat the oil to 175°C.", False),
    ],
)
def test_cooked_through_cues(step: str, cued: bool) -> None:
    assert bool(rules.COOKED_THROUGH.search(step)) is cued


# The rules themselves.


def test_every_exception_names_a_recipe(seed: tuple[Recipe, ...]) -> None:
    names = {recipe.name for recipe in seed}
    assert sorted(rules.every_exception() - names) == []


def test_every_near_miss_id_is_in_the_catalog(
    real_catalog: IngredientCatalog,
) -> None:
    assert sorted(rules.NOT_THE_NAMED_FOOD - set(real_catalog.by_id)) == []


def test_every_strong_ingredient_is_in_the_catalog(
    real_catalog: IngredientCatalog,
) -> None:
    assert sorted(set(rules.MAX_TSP_PER_SERVING) - set(real_catalog.by_id)) == []


@pytest.mark.parametrize(
    ("steps", "minutes"),
    [
        (("Simmer for 10 to 12 minutes.",), 12),
        (("Bake for 1 hour.", "Fry for 3 minutes."), 63),
        (("Marinate for 2 hours.", "Grill for 8 minutes."), 8),
        (("Let it set for 2 to 3 hours, then cut.",), 0),
        # Cooking words that start like a wait still count.
        (("Add the green chillies and fry for 2 minutes.",), 2),
        (("Add the curry leaves and saute for 1 minute.",), 1),
        (("Dry roast the spices for 3 minutes.",), 3),
        # "The rest of" is what is left over, not a wait.
        (("Heat the rest of the oil and fry for 2 minutes.",), 2),
        (("Let it sit for 10 minutes.",), 0),
        # A wait in one clause leaves the cooking in the others.
        (("Bake for 25 minutes, then let stand 10 minutes.",), 25),
        (("Spread on a cloth to dry completely for about 3 hours.",), 0),
        (("Cover and simmer for 90 minutes to 2 hours.",), 120),
    ],
)
def test_step_minutes_skip_waits(steps: tuple[str, ...], minutes: float) -> None:
    assert rules.step_minutes(steps) == minutes


def test_an_unused_ingredient_is_named(
    seed_book: RecipeBook, real_catalog: IngredientCatalog
) -> None:
    recipe = next(r for r in seed_book.recipes if r.name == "Carrot Poriyal")
    content = seed_book.content[recipe.id]
    lemon = real_catalog.by_id["lemon"]
    with_lemon = replace(recipe, ingredients=(*recipe.ingredients, lemon))
    assert rules.unused_ingredients(with_lemon, content) == [
        Problem("unused", "Lemon isn't used in any step.")
    ]
    assert rules.unused_ingredients(recipe, content) == []


def test_a_sibling_ingredient_does_not_count_as_used(
    seed_book: RecipeBook,
) -> None:
    """A shared word is not a mention: turmeric powder in a step doesn't use
    the red chilli powder."""
    recipe = next(r for r in seed_book.recipes if r.name == "Methi Paneer Scramble")
    content = seed_book.content[recipe.id]
    assert any(i.id == "red-chilli-powder" for i in recipe.ingredients)
    steps = [
        re.sub(r"(?i)\b(?:red )?chilli(?:es)?(?: powder)?\b", "spice", step)
        for step in content.steps
    ]
    steps.append("Stir in the turmeric powder.")
    found = rules.unused_ingredients(recipe, replace(content, steps=tuple(steps)))
    assert Problem("unused", "Red chilli powder isn't used in any step.") in found
