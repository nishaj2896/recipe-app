"""Rules for recipes that load fine but would still be wrong (ADR-0026 rule 5).

The loader already blocks broken structure: unknown ingredients, amounts in
steps, missing tags. These rules catch the next kind of mistake, the kinds
the December 2026 accuracy audit found by hand: a dish named for an
ingredient it doesn't use, a spoon of something strong per person where a
pinch was meant, a hundredfold typo in grams, a pan of frying oil in a
recipe that never fries, steps that take far longer than the time shown, or
an ingredient listed but never used.

CI runs every rule over the whole book (tests/infra/test_recipe_content_rules.py),
and the admin runs them on each draft when a changeset is checked (ADR-0028
rule 3), so both give the same answer. Each rule has an exception list keyed
by recipe name, with the reason. An exception is a reviewed decision; keep
the reason specific.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from recipe_app.domain.catalog import Ingredient
from recipe_app.domain.content import Amount, RecipeContent
from recipe_app.domain.nutrition import grams
from recipe_app.domain.recipe import Recipe
from recipe_app.domain.units import Unit

Weights = Mapping[tuple[str, Unit], float]


@dataclass(frozen=True, slots=True)
class Problem:
    """One rule a recipe breaks, in words a writer can act on."""

    rule: str
    message: str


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


def named_for(recipe: Recipe) -> list[Problem]:
    if recipe.name in NAMED_FOR_EXCEPTIONS:
        return []
    name = recipe.name.lower()
    items = list(recipe.ingredients)
    return [
        Problem("named-for", f"The name promises {_said(words)}, but no ingredient is.")
        for words, uses in NAMED_FOR
        if re.search(rf"\b(?:{words})\b", name) and not uses(items)
    ]


def _said(words: str) -> str:
    return words.split("|")[0].removesuffix("s?")


# --------------------------------------------------------------------------
# Amounts per serving.

SPOON_TSP = {"tsp": 1.0, "tbsp": 3.0, "cup": 48.0, "pinch": 1 / 16}


@dataclass(frozen=True, slots=True)
class Line:
    ingredient: Ingredient
    amount: Amount
    serves: int

    @property
    def tsp_per_serving(self) -> float | None:
        per = SPOON_TSP.get(self.amount.unit.value)
        return None if per is None else self.amount.value * per / self.serves


def lines(recipe: Recipe, content: RecipeContent) -> Iterator[Line]:
    for ingredient, amount in zip(recipe.ingredients, content.amounts, strict=True):
        if amount is not None:
            yield Line(ingredient, amount, content.serves)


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


def strong(recipe: Recipe, content: RecipeContent) -> list[Problem]:
    return [
        Problem(
            "strong",
            f"{line.ingredient.name}: {line.tsp_per_serving:.2f} tsp a serving, "
            f"more than the {MAX_TSP_PER_SERVING[line.ingredient.id]:g} tsp a dish "
            "can take.",
        )
        for line in lines(recipe, content)
        if line.ingredient.id in MAX_TSP_PER_SERVING
        and (recipe.name, line.ingredient.id) not in STRONG_EXCEPTIONS
        and (line.tsp_per_serving or 0) > MAX_TSP_PER_SERVING[line.ingredient.id]
    ]


# 3. No solid ingredient weighs more than this per serving: catches a typo
# of 10 or 100 times. Liquids and frying fat are rule 4's business.
MAX_SOLID_G_PER_SERVING = 600
LIQUID_CATEGORIES = frozenset({"plant-based-milks", "oils-and-fats"})
LIQUID_IDS = frozenset({"water", "milk", "vegetable-stock", "chicken-stock"})


def impossible_weight(
    recipe: Recipe, content: RecipeContent, weights: Weights
) -> list[Problem]:
    found = []
    for line in lines(recipe, content):
        if (
            line.ingredient.category in LIQUID_CATEGORIES
            or line.ingredient.id in LIQUID_IDS
        ):
            continue
        weight = grams(line.ingredient.id, line.amount, weights)
        if weight is not None and weight / line.serves > MAX_SOLID_G_PER_SERVING:
            found.append(
                Problem(
                    "weight",
                    f"{line.ingredient.name}: {weight / line.serves:.0f} g a serving, "
                    "likely a typo.",
                )
            )
    return found


# 4. Frying fat by the cup only makes sense if a step fries in it.
FRYING_FAT_G_PER_SERVING = 40
FRIES = re.compile(r"\bfr(?:y|ies|ied|ying)\b", re.IGNORECASE)
FAT_EXCEPTIONS: dict[str, str] = {
    "Chicken Kebab with Garlic Sauce": "the oil is whipped into toum, a garlic sauce",
    "Kai Jeow": "puffed in a wok of hot oil; the steps say cook, not fry",
}


def pan_of_fat(
    recipe: Recipe, content: RecipeContent, weights: Weights
) -> list[Problem]:
    if recipe.name in FAT_EXCEPTIONS:
        return []
    found = []
    for line in lines(recipe, content):
        if line.ingredient.category != "oils-and-fats":
            continue
        weight = grams(line.ingredient.id, line.amount, weights)
        if weight is None or weight / line.serves <= FRYING_FAT_G_PER_SERVING:
            continue
        if not any(FRIES.search(step) for step in content.steps):
            found.append(
                Problem(
                    "frying-fat",
                    f"{line.ingredient.name}: enough to fry in, but no step fries.",
                )
            )
    return found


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


def step_minutes(steps: tuple[str, ...]) -> float:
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


def steps_fit_time(recipe: Recipe, content: RecipeContent) -> list[Problem]:
    if recipe.name in TIME_EXCEPTIONS:
        return []
    written = step_minutes(content.steps)
    if written > recipe.total_minutes * 1.5 + 10:
        return [
            Problem(
                "time",
                f"The steps add up to {written:.0f} m of cooking, but the recipe "
                f"shows {recipe.total_minutes} m.",
            )
        ]
    return []


# --------------------------------------------------------------------------
# 6. Serves is a household number.


def serves_household(content: RecipeContent) -> list[Problem]:
    if 1 <= content.serves <= 12:
        return []
    return [Problem("serves", f"Serves {content.serves}; it must be 1 to 12.")]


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


def poultry_cue(recipe: Recipe, content: RecipeContent) -> list[Problem]:
    if recipe.name in POULTRY_EXCEPTIONS or not any(
        item.id in RAW_POULTRY for item in recipe.ingredients
    ):
        return []
    if any(COOKED_THROUGH.search(step) for step in content.steps):
        return []
    return [
        Problem(
            "poultry",
            "Raw poultry needs a step that says how to tell it is cooked through "
            "(for example: no pink inside, or 75°C).",
        )
    ]


# --------------------------------------------------------------------------
# 8. Every ingredient is used in a step. A step may name it by its catalog
# name, a search term or the name's last word ("chillies" for "green
# chillies"), singular or plural.
# Water listed "to taste" for boiling is implied by a step that boils.
IMPLIED_WHEN = {"water": re.compile(r"\bboil", re.IGNORECASE)}
UNUSED_EXCEPTIONS: dict[str, str] = {}


def _forms(item: Ingredient) -> set[str]:
    found: set[str] = set()
    for name in {item.name, *item.search_terms, item.id.replace("-", " ")}:
        name = re.sub(r"\(.*?\)", "", name).strip().lower()
        words = name.split()
        for form in (name, words[-1] if words else ""):
            found.add(form)
            for ending, instead in (("ies", "y"), ("es", ""), ("s", "")):
                if form.endswith(ending) and len(form) > len(ending) + 2:
                    found.add(form[: -len(ending)] + instead)
    return {form for form in found if len(form) >= 3}


def unused_ingredients(recipe: Recipe, content: RecipeContent) -> list[Problem]:
    if recipe.name in UNUSED_EXCEPTIONS:
        return []
    steps = " ".join(content.steps).lower()
    found = []
    for item in recipe.ingredients:
        implied = IMPLIED_WHEN.get(item.id)
        if implied and implied.search(steps):
            continue
        if not any(re.search(rf"\b{re.escape(form)}", steps) for form in _forms(item)):
            found.append(Problem("unused", f"{item.name} isn't used in any step."))
    return found


# --------------------------------------------------------------------------


def recipe_problems(
    recipe: Recipe, content: RecipeContent, weights: Weights
) -> list[Problem]:
    """Every rule this recipe breaks, in rule order."""
    return [
        *named_for(recipe),
        *strong(recipe, content),
        *impossible_weight(recipe, content, weights),
        *pan_of_fat(recipe, content, weights),
        *steps_fit_time(recipe, content),
        *serves_household(content),
        *poultry_cue(recipe, content),
        *unused_ingredients(recipe, content),
    ]


def every_exception() -> set[str]:
    """The recipe names the exception lists name, so a test can check each exists."""
    return (
        set(NAMED_FOR_EXCEPTIONS)
        | {name for name, _ in STRONG_EXCEPTIONS}
        | set(TIME_EXCEPTIONS)
        | set(FAT_EXCEPTIONS)
        | set(POULTRY_EXCEPTIONS)
        | set(UNUSED_EXCEPTIONS)
    )
