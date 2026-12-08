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


# Ids that contain a name word but are not that food: a "Chicken ..." dish
# made with only stock, or an "Egg ..." dish made with egg noodles, is wrong.
NOT_THE_NAMED_FOOD = frozenset(
    {
        "chicken-stock",
        "beef-stock",
        "beef-bones",
        "beef-tallow",
        "egg-noodles",
        "egg-pasta",
        "sweet-potato",
        "sweet-potato-noodles",
        "potato-starch",
        "dry-mango-powder",
        "mango-chutney",
        "mango-pickle",
        "mangodi",
        "coconut-oil",
        "coconut-sugar",
        "coconut-flour",
        "coconut-butter",
    }
)


def _any_id(*parts: str) -> Callable[[list[Ingredient]], bool]:
    return lambda items: any(
        part in item.id
        for item in items
        if item.id not in NOT_THE_NAMED_FOOD
        for part in parts
    )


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
    (r"aloo|(?<!sweet )potato(?:es)?|batata", _any_id("potato")),
    (
        r"sweet potato(?:es)?|shakarkandi",
        lambda items: any(i.id == "sweet-potato" for i in items),
    ),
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
# Whole words only: "chilli", "curry leaves" and "dry roast" are cooking, not
# waiting, so a prefix match would skip real cooking time.
WAITS = re.compile(
    r"\b(?:soak(?:s|ed|ing)?|marinat(?:e|es|ed|ing)|rest(?!\s+of\b)(?:s|ed|ing)?"
    r"|chill(?:s|ed|ing)?|ferment(?:s|ed|ing)?|refrigerat(?:e|ed|ing)|fridge"
    r"|freez(?:e|es|ing)|frozen|cool(?:s|ed|ing)?|set(?:s|ting)?|stand(?:s|ing)?"
    r"|overnight|prove(?:s|d)?|proving|proof(?:s|ed|ing)?|rise(?:s|n)?|rising"
    r"|double(?:s|d)?|steep(?:s|ed|ing)?|infuse(?:s|d)?|infusing|cure(?:s|d)?|curing"
    r"|leave|let (?:it |them )?(?:rest|stand|cool|sit|set)|sun[- ]dry"
    r"|to dry|dry (?:out|completely|in the sun))\b",
    re.IGNORECASE,
)
# A step can cook and then wait ("Bake 25 minutes, then let stand 10"): each
# clause counts on its own.
CLAUSE = re.compile(r";|\.\s|,\s*then\b|\bthen\b", re.IGNORECASE)
DURATION = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s*(?:to|-|\u2013|or)\s*(\d+(?:\.\d+)?))?\s*"
    r"(minutes?|mins?|hours?|hrs?)\b",
    re.IGNORECASE,
)
# "90 minutes to 2 hours" is one range, read as its upper end.
MIXED_RANGE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:minutes?|mins?)\s*(?:to|-|\u2013|or)\s*"
    r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b",
    re.IGNORECASE,
)
TIME_EXCEPTIONS: dict[str, str] = {
    "Kashmiri Rogan Josh Pulao": (
        "a step gives the open-pan alternative (90 minutes) to pressure cooking"
    ),
}


def _step_minutes(steps: tuple[str, ...]) -> float:
    total = 0.0
    for clause in (part for step in steps for part in CLAUSE.split(step)):
        if WAITS.search(clause):
            continue
        for hours in MIXED_RANGE.findall(clause):
            total += float(hours) * 60
        clause = MIXED_RANGE.sub(" ", clause)
        for low, high, unit in DURATION.findall(clause):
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


# 7. Raw poultry is cooked through, and a step says how to tell. "Tender" or
# "the leg moves easily" is not enough: undercooked chicken can be tender.
# Every poultry id in the catalog is raw meat; stock and eggs are other ids.
RAW_POULTRY = frozenset(
    {"chicken", "chicken-liver", "chicken-mince", "country-chicken", "duck", "turkey"}
)
POULTRY_WORDS = re.compile(r"\b(?:chicken|duck|turkey|hen|quail|goose|poussin)\b")
COOKED_THROUGH = re.compile(
    "|".join(
        [
            r"cooked through",
            r"no pink",
            r"no longer pink",
            r"white right through",
            # "the juices run clear", "the juices at the thigh run clear"
            r"juices (?:\w+ ){0,3}runs? clear",
            r"clear juices",
            # A thermometer in the thickest part: 75°C (74°C is 165°F).
            r"\b7[45] ?°c",
        ]
    ),
    re.IGNORECASE,
)
POULTRY_EXCEPTIONS: dict[str, str] = {
    "Monte Cristo Sandwich": "sliced roast turkey, already cooked, layered cold",
}


def test_raw_poultry_has_a_cooked_through_cue(seed_book: RecipeBook) -> None:
    wrong = [
        recipe.name
        for recipe in seed_book.recipes
        if recipe.name not in POULTRY_EXCEPTIONS
        and any(item.id in RAW_POULTRY for item in recipe.ingredients)
        and not any(
            COOKED_THROUGH.search(step) for step in seed_book.content[recipe.id].steps
        )
    ]
    assert wrong == []


def test_every_poultry_id_is_listed_as_raw_poultry(
    real_catalog: IngredientCatalog,
) -> None:
    poultry = {
        item.id
        for item in real_catalog.by_id.values()
        if item.category == "meat-and-poultry"
        and POULTRY_WORDS.search(f"{item.id.replace('-', ' ')} {item.name.lower()}")
    }
    assert sorted(poultry ^ RAW_POULTRY) == []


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
    assert bool(COOKED_THROUGH.search(step)) is cued


# The rules themselves.


def test_every_exception_names_a_recipe(seed: tuple[Recipe, ...]) -> None:
    names = {recipe.name for recipe in seed}
    listed = (
        set(NAMED_FOR_EXCEPTIONS)
        | {name for name, _ in STRONG_EXCEPTIONS}
        | set(TIME_EXCEPTIONS)
        | set(FAT_EXCEPTIONS)
        | set(POULTRY_EXCEPTIONS)
    )
    assert sorted(listed - names) == []


def test_every_near_miss_id_is_in_the_catalog(
    real_catalog: IngredientCatalog,
) -> None:
    assert sorted(NOT_THE_NAMED_FOOD - set(real_catalog.by_id)) == []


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
    assert _step_minutes(steps) == minutes
