"""Rules for recipes that load fine but would still be wrong (ADR-0026 rule 5).

The loader already blocks broken structure: unknown ingredients, amounts in
steps, missing tags. These tests catch the next kind of mistake, the kinds
the December 2026 accuracy audit found by hand: a dish named for an
ingredient it doesn't use, a spoon of something strong per person where a
pinch was meant, a hundredfold typo in grams, a pan of frying oil in a
recipe that never fries, or steps that take far longer than the time shown.

Each rule has an exception list keyed by recipe name, with the reason. An
exception is a reviewed decision; keep the reason specific.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest

from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import Ingredient, IngredientCatalog
from recipe_app.domain.content import Amount
from recipe_app.domain.nutrition import NutritionTables, grams
from recipe_app.domain.recipe import Recipe
from recipe_app.infra.data import load_nutrition
from tests.domain.factories import DATA_DIR

# --------------------------------------------------------------------------
# 1. A dish named for an ingredient uses it.


def _any_id(*parts: str) -> Callable[[list[Ingredient]], bool]:
    return lambda items: any(part in item.id for item in items for part in parts)


def _category(name: str) -> Callable[[list[Ingredient]], bool]:
    return lambda items: any(item.category == name for item in items)


NAMED_FOR: list[tuple[str, Callable[[list[Ingredient]], bool]]] = [
    (r"paneer", _any_id("paneer")),
    (r"chicken|murgh|kozhi|kodi", _any_id("chicken")),
    (r"mutton|gosht", _any_id("mutton", "goat", "lamb")),
    (r"lamb", _any_id("lamb", "mutton")),
    (r"beef", _any_id("beef")),
    (r"pork", _any_id("pork")),
    (r"prawns?|shrimps?|jhinga|chemmeen|royyala", _any_id("prawn", "shrimp")),
    (r"eggs?|anda|mutta|motte|dimer|guddu", _any_id("egg")),
    (r"aloo|potato(?:es)?|batata", _any_id("potato")),
    (r"palak|spinach", _any_id("spinach")),
    (r"gobi|cauliflower", _any_id("cauliflower")),
    (r"mushrooms?", _any_id("mushroom")),
    (r"tofu", _any_id("tofu")),
    (r"pongal", _any_id("moong")),
    (r"carbonara", _any_id("egg")),
    (r"fish|meen|machli|macher", _category("fish-and-seafood")),
    (r"dal|daal|dhal", _category("dals-and-pulses")),
    (r"mango|aam", _any_id("mango")),
    (r"coconut|nariyal|thengai", _any_id("coconut")),
    (
        r"rice|chawal|bhaat|sadam|annam|pulao|biryani",
        lambda items: any(
            "rice" in i.id or i.category == "rice-and-grains" for i in items
        ),
    ),
]

NAMED_FOR_EXCEPTIONS: dict[str, str] = {
    "Cauliflower Rice Upma": "the 'rice' is grated cauliflower",
    "Kodi Guddu Pulusu": "kodi guddu is Telugu for hen's egg; no chicken meat",
    "Burmese Tofu": "Shan tofu is set chickpea flour, not soy tofu",
    "Chicken-Fried Steak": "beef steak fried the way chicken is",
    "Goan Pork Sausage Pulao": "the pork is in the chorizo",
}


def test_every_dish_uses_what_its_name_promises(seed: tuple[Recipe, ...]) -> None:
    wrong = []
    for recipe in seed:
        if recipe.name in NAMED_FOR_EXCEPTIONS:
            continue
        name = recipe.name.lower()
        items = list(recipe.ingredients)
        for words, uses in NAMED_FOR:
            if re.search(rf"\b(?:{words})\b", name) and not uses(items):
                wrong.append(f"{recipe.name}: named for '{words}'")
    assert wrong == []


# --------------------------------------------------------------------------
# Amounts per serving.

SPOON_TSP = {"tsp": 1.0, "tbsp": 3.0, "cup": 48.0, "pinch": 1 / 16}


@dataclass(frozen=True)
class Line:
    recipe: Recipe
    ingredient: Ingredient
    amount: Amount
    serves: int
    steps: tuple[str, ...]

    @property
    def tsp_per_serving(self) -> float | None:
        per = SPOON_TSP.get(self.amount.unit.value)
        return None if per is None else self.amount.value * per / self.serves


def _lines(book: RecipeBook) -> Iterator[Line]:
    for recipe in book.recipes:
        content = book.content[recipe.id]
        for ingredient, amount in zip(recipe.ingredients, content.amounts, strict=True):
            if amount is not None:
                yield Line(recipe, ingredient, amount, content.serves, content.steps)


@pytest.fixture(scope="module")
def tables() -> NutritionTables:
    return load_nutrition(DATA_DIR)


# 2. Strong ingredients: the most a serving takes, in teaspoons. A spoon where
# a pinch was meant makes a dish inedible (or, for baking soda, harmful).
MAX_TSP_PER_SERVING = {
    "salt": 1.0,
    "red-chilli-powder": 1.5,
    "kashmiri-chilli-powder": 1.5,
    "turmeric": 0.5,
    "asafoetida": 0.25,
    "baking-soda": 0.5,
    "baking-powder": 1.5,
    "garam-masala": 1.0,
    "black-pepper": 1.0,
    "cumin-seeds": 1.0,
}
STRONG_EXCEPTIONS: dict[tuple[str, str], str] = {
    ("Soft Pretzels", "baking-soda"): "a baking-soda bath, poured away",
    ("Steak au Poivre", "black-pepper"): "a crushed-pepper crust is the dish",
    ("Xinjiang Lamb Skewers", "cumin-seeds"): "a cumin crust is the dish",
}


def test_no_serving_takes_a_spoonful_of_something_strong(
    seed_book: RecipeBook,
) -> None:
    wrong = [
        f"{line.recipe.name}: {line.ingredient.id} {line.tsp_per_serving:.2f} tsp"
        for line in _lines(seed_book)
        if line.ingredient.id in MAX_TSP_PER_SERVING
        and (line.recipe.name, line.ingredient.id) not in STRONG_EXCEPTIONS
        and (line.tsp_per_serving or 0) > MAX_TSP_PER_SERVING[line.ingredient.id]
    ]
    assert wrong == []


# 3. No solid ingredient weighs more than this per serving: catches a typo
# of 10 or 100 times. Liquids and frying fat are rule 4's business.
MAX_SOLID_G_PER_SERVING = 600
LIQUID_CATEGORIES = frozenset({"plant-based-milks", "oils-and-fats"})
LIQUID_IDS = frozenset({"water", "milk", "vegetable-stock", "chicken-stock"})


def test_no_serving_holds_an_impossible_weight(
    seed_book: RecipeBook, tables: NutritionTables
) -> None:
    wrong = []
    for line in _lines(seed_book):
        if (
            line.ingredient.category in LIQUID_CATEGORIES
            or line.ingredient.id in LIQUID_IDS
        ):
            continue
        weight = grams(line.ingredient.id, line.amount, tables.weights)
        if weight is not None and weight / line.serves > MAX_SOLID_G_PER_SERVING:
            wrong.append(
                f"{line.recipe.name}: {line.ingredient.id} "
                f"{weight / line.serves:.0f} g a serving"
            )
    assert wrong == []


# 4. Frying fat by the cup only makes sense if a step fries in it.
FRYING_FAT_G_PER_SERVING = 40
FRIES = re.compile(r"\bfr(?:y|ies|ied|ying)\b", re.IGNORECASE)
FAT_EXCEPTIONS: dict[str, str] = {
    "Chicken Kebab with Garlic Sauce": "the oil is whipped into toum, a garlic sauce",
    "Kai Jeow": "puffed in a wok of hot oil; the steps say cook, not fry",
}


def test_a_pan_of_fat_is_only_there_to_fry_in(
    seed_book: RecipeBook, tables: NutritionTables
) -> None:
    wrong = []
    for line in _lines(seed_book):
        if (
            line.ingredient.category != "oils-and-fats"
            or line.recipe.name in FAT_EXCEPTIONS
        ):
            continue
        weight = grams(line.ingredient.id, line.amount, tables.weights)
        if weight is None or weight / line.serves <= FRYING_FAT_G_PER_SERVING:
            continue
        if not any(FRIES.search(step) for step in line.steps):
            wrong.append(f"{line.recipe.name}: {line.ingredient.id} never fries")
    assert wrong == []


# 5. The cooking times written in the steps fit the time shown. Waits
# (soaking, marinating, resting, setting, chilling...) don't count, as in
# ADR-0003 rule 10, so a step that waits is skipped.
WAITS = re.compile(
    r"\b(?:soak|marinat|rest|chill|ferment|refrigerat|fridge|freez|cool|set"
    r"|stand|overnight|prove|proof|rise|double|steep|infuse|dry|cure|leave)",
    re.IGNORECASE,
)
DURATION = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s*(?:to|-|\u2013|or)\s*(\d+(?:\.\d+)?))?\s*"
    r"(minutes?|mins?|hours?|hrs?)\b",
    re.IGNORECASE,
)
TIME_EXCEPTIONS: dict[str, str] = {
    "Kashmiri Rogan Josh Pulao": (
        "a step gives the open-pan alternative (90 minutes) to pressure cooking"
    ),
}


def _step_minutes(steps: tuple[str, ...]) -> float:
    total = 0.0
    for step in steps:
        if WAITS.search(step):
            continue
        for low, high, unit in DURATION.findall(step):
            minutes = float(high or low)
            total += minutes * 60 if unit.lower().startswith("h") else minutes
    return total


def test_the_steps_fit_the_time_shown(seed_book: RecipeBook) -> None:
    wrong = []
    for recipe in seed_book.recipes:
        if recipe.name in TIME_EXCEPTIONS:
            continue
        written = _step_minutes(seed_book.content[recipe.id].steps)
        if written > recipe.total_minutes * 1.5 + 10:
            shown = recipe.total_minutes
            wrong.append(f"{recipe.name}: steps say {written:.0f} m, shown {shown} m")
    assert wrong == []


# 6. Serves is a household number.
def test_every_recipe_serves_1_to_12(seed_book: RecipeBook) -> None:
    wrong = [
        f"{r.name}: serves {seed_book.content[r.id].serves}"
        for r in seed_book.recipes
        if not 1 <= seed_book.content[r.id].serves <= 12
    ]
    assert wrong == []


# The rules themselves.


def test_every_exception_names_a_recipe(seed: tuple[Recipe, ...]) -> None:
    names = {recipe.name for recipe in seed}
    listed = (
        set(NAMED_FOR_EXCEPTIONS)
        | {name for name, _ in STRONG_EXCEPTIONS}
        | set(TIME_EXCEPTIONS)
        | set(FAT_EXCEPTIONS)
    )
    assert sorted(listed - names) == []


def test_every_strong_ingredient_is_in_the_catalog(
    real_catalog: IngredientCatalog,
) -> None:
    assert sorted(set(MAX_TSP_PER_SERVING) - set(real_catalog.by_id)) == []


@pytest.mark.parametrize(
    ("steps", "minutes"),
    [
        (("Simmer for 10 to 12 minutes.",), 12),
        (("Bake for 1 hour.", "Fry for 3 minutes."), 63),
        (("Marinate for 2 hours.", "Grill for 8 minutes."), 8),
        (("Let it set for 2 to 3 hours, then cut.",), 0),
    ],
)
def test_step_minutes_skip_waits(steps: tuple[str, ...], minutes: float) -> None:
    assert _step_minutes(steps) == minutes
