"""Nutrition per serving, worked out from a recipe's main ingredients (ADR-0020).

Two data files feed it: nutrients per 100 g for each counted ingredient
(data/nutrients.v1.toml) and grams for each unit an ingredient is written in
(data/unit-weights.v1.toml). Both are parsed here; the checks that every
recipe is covered live with the data tests.
"""

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType

from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import Ingredient
from recipe_app.domain.content import Amount
from recipe_app.domain.nutrition_facts import Badge, NutritionFacts
from recipe_app.domain.units import Unit

# Rule 2: whole categories that never count in the displayed numbers.
OILS_AND_FATS = "oils-and-fats"
NOT_COUNTED_CATEGORIES = frozenset(
    {OILS_AND_FATS, "spices-and-seasonings", "fresh-herbs", "drinks-and-water"}
)
# Rule 2: additives too small to move any number (leaveners, extracts, flower
# waters, colouring, setting agents, edible gums) and shirataki, which has
# next to none.
NEGLIGIBLE_INGREDIENTS = frozenset(
    {
        "active-dry-yeast",
        "almond-extract",
        "almond-gum",
        "baking-powder",
        "baking-soda",
        "cream-of-tartar",
        "fruit-salt",
        "gelatin",
        "kewra-water",
        "liquid-food-colouring",
        "orange-blossom-water",
        "rose-water",
        "shirataki-noodles",
        "vanilla-extract",
    }
)
# Rule 6: cooking fat above this much per serving is for deep-frying, and
# only FRYING_FAT_ABSORBED_G of it counts. Both are tablespoons of oil (13.6 g).
# For oil this applies to the badge calories; for ghee, which the displayed
# numbers count, it applies to those too. Butter is left out: a lot of butter
# a serving is a sauce that is eaten (hollandaise), not a frying medium.
FRYING_FAT_THRESHOLD_G = 4 * 13.6
FRYING_FAT_ABSORBED_G = 2 * 13.6
FRYING_FATS = frozenset({"ghee"})

MASS_GRAMS = {Unit.G: 1.0, Unit.KG: 1000.0}
STATES = frozenset({"dry", "raw", "cooked", "as-sold"})
NUTRIENT_FIELDS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g")
# Where a value comes from, kept with it (ADR-0028 phase 0): the USDA
# record's name, why a proxy record stands in, where an iron value comes from,
# what the edible share leaves out, and any other note. Text only; nothing
# reads them at runtime.
NOTE_FIELDS = ("fdc_name", "proxy_reason", "iron_note", "edible_note", "note")
NUTRIENTS_ENTRY_FIELDS = frozenset(
    {
        "id",
        "fdc_id",
        "state",
        "proxy",
        "edible",
        "variant_of",
        "iron_mg",
        *NUTRIENT_FIELDS,
        *NOTE_FIELDS,
    }
)
WEIGHT_ENTRY_FIELDS = frozenset({"id", "unit", "grams"})

# Rule 6: claim thresholds from EU Regulation 1924/2006.
HIGH_PROTEIN_SHARE = 0.20
SOURCE_PROTEIN_SHARE = 0.12
HIGH_FIBRE_PER_100_KCAL = 3.0
SOURCE_FIBRE_PER_100_KCAL = 1.5
KCAL_PER_G_PROTEIN = 4
# Rule 6: a serving also needs this much of the nutrient itself, so a
# chutney or a salad never earns a badge on a handful of calories.
MIN_PROTEIN_G = {"high": 10.0, "source": 5.0}
MIN_FIBRE_G = {"high": 6.0, "source": 3.0}
# Rule 9: the bar every recipe in data/recipes/iron-rich.toml clears. 4.2 mg
# is 30% of the 14 mg reference intake (EU Regulation 1169/2011), and the
# density test keeps a large portion from passing on size alone.
IRON_RICH_MG = 4.2
IRON_RICH_MG_PER_100_KCAL = 1.0


class NutritionError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Nutrients:
    """Per 100 g. A nutrient USDA has no value for is 0.

    `edible` is the share of a written weight that is eaten, for ingredients
    bought with bone (rule 3). `variant_of` names the catalog ingredient an
    entry is a cut or form of; a recipe line picks it with `nutrients = ...`.
    """

    kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fibre_g: float
    sugar_g: float
    edible: float = 1.0
    variant_of: str | None = None
    # Rule 9: iron is recorded, not shown. None when the entry doesn't say.
    iron_mg: float | None = None


@dataclass(frozen=True, slots=True)
class NutritionTables:
    nutrients: Mapping[str, Nutrients]
    weights: Mapping[tuple[str, Unit], float]


def counts(ingredient: Ingredient) -> bool:
    """Whether an ingredient counts in the displayed numbers (rule 2)."""
    return (
        ingredient.category not in NOT_COUNTED_CATEGORIES
        and ingredient.id not in NEGLIGIBLE_INGREDIENTS
    )


def needs_data(ingredient: Ingredient) -> bool:
    """Counted ingredients, plus oils and fats for the badge tests (rule 6)."""
    return counts(ingredient) or ingredient.category == OILS_AND_FATS


def parse_nutrition(nutrients_raw: bytes, weights_raw: bytes) -> NutritionTables:
    problems: list[str] = []
    nutrients = _parse_nutrients(nutrients_raw, problems)
    weights = _parse_weights(weights_raw, problems)
    if problems:
        raise NutritionError(problems)
    return NutritionTables(MappingProxyType(nutrients), MappingProxyType(weights))


def grams(
    ingredient_id: str, amount: Amount, weights: Mapping[tuple[str, Unit], float]
) -> float | None:
    """The weight of one written amount, or None when no weight is known."""
    if amount.unit in MASS_GRAMS:
        return amount.value * MASS_GRAMS[amount.unit]
    per_unit = weights.get((ingredient_id, amount.unit))
    return None if per_unit is None else amount.value * per_unit


def missing_data(
    ingredients: Sequence[Ingredient],
    amounts: Sequence[Amount | None],
    tables: NutritionTables,
) -> list[str]:
    """What a recipe needs from the two files and doesn't find (rule 4)."""
    problems: list[str] = []
    for ingredient, amount in zip(ingredients, amounts, strict=True):
        if amount is None or not needs_data(ingredient):
            continue
        key = _key(ingredient, amount)
        entry = tables.nutrients.get(key)
        if entry is None:
            problems.append(f"no nutrients for {key!r}")
        elif key != ingredient.id and entry.variant_of != ingredient.id:
            problems.append(f"{key!r} is not a variant of {ingredient.id!r}")
        if _grams(ingredient, amount, tables.weights) is None:
            problems.append(f"no weight for {ingredient.id!r} in {amount.unit}")
    return problems


def nutrition_facts(
    ingredients: Sequence[Ingredient],
    amounts: Sequence[Amount | None],
    serves: int,
    tables: NutritionTables,
) -> NutritionFacts:
    """Per-serving numbers and badges for one recipe (rules 2, 5 and 6).

    Raises NutritionError when the data files don't cover the recipe; CI
    keeps that from happening for the recipes on main.
    """
    problems = missing_data(ingredients, amounts, tables)
    if problems:
        raise NutritionError(problems)
    shown = [0.0] * len(NUTRIENT_FIELDS)
    oil_g = oil_kcal = 0.0
    for ingredient, amount in zip(ingredients, amounts, strict=True):
        if amount is None or not needs_data(ingredient):
            continue
        weight = _grams(ingredient, amount, tables.weights)
        if weight is None:  # missing_data above already ruled this out
            raise NutritionError([f"no weight for {ingredient.id!r}"])
        per_100 = tables.nutrients[_key(ingredient, amount)]
        weight *= per_100.edible
        if ingredient.category == OILS_AND_FATS:
            oil_g += weight
            oil_kcal += weight * per_100.kcal / 100
            continue
        if ingredient.id in FRYING_FATS:
            weight = _absorbed(weight / serves) * serves
        for index, field in enumerate(NUTRIENT_FIELDS):
            shown[index] += weight * getattr(per_100, field) / 100
    kcal, protein, carbs, fat, fibre, sugar = (value / serves for value in shown)
    oil_g, oil_kcal = oil_g / serves, oil_kcal / serves
    if oil_g > 0:
        oil_kcal *= _absorbed(oil_g) / oil_g
    shown_kcal = _round_kcal(kcal)
    iron = iron_mg(ingredients, amounts, serves, tables)
    return NutritionFacts(
        kcal=shown_kcal,
        protein_g=_round_grams(protein),
        carbs_g=_round_grams(carbs),
        fat_g=_round_grams(fat),
        fibre_g=_round_grams(fibre),
        sugar_g=_round_grams(sugar),
        badges=badges(protein, fibre, kcal + oil_kcal),
        iron_rich=iron is not None and is_iron_rich(iron, shown_kcal),
    )


def iron_mg(
    ingredients: Sequence[Ingredient],
    amounts: Sequence[Amount | None],
    serves: int,
    tables: NutritionTables,
) -> float | None:
    """Iron per serving from the counted ingredients (rule 9), unrounded.

    None when a counted ingredient's entry records no iron, so a gap in the
    data never passes for a low number.
    """
    total = 0.0
    for ingredient, amount in zip(ingredients, amounts, strict=True):
        if amount is None or not counts(ingredient):
            continue
        weight = _grams(ingredient, amount, tables.weights)
        per_100 = tables.nutrients.get(_key(ingredient, amount))
        if weight is None or per_100 is None or per_100.iron_mg is None:
            return None
        total += weight * per_100.edible * per_100.iron_mg / 100
    return total / serves


def is_iron_rich(iron_mg_per_serving: float, kcal_per_serving: float) -> bool:
    """At least 4.2 mg a serving and 1 mg per 100 kcal (rule 9)."""
    return (
        iron_mg_per_serving >= IRON_RICH_MG
        and kcal_per_serving > 0
        and iron_mg_per_serving * 100 / kcal_per_serving >= IRON_RICH_MG_PER_100_KCAL
    )


def with_nutrition(book: RecipeBook, tables: NutritionTables) -> RecipeBook:
    """Every recipe in the book with its per-serving nutrition attached."""
    recipes = []
    for recipe in book.recipes:
        content = book.content[recipe.id]
        facts = nutrition_facts(
            recipe.ingredients, content.amounts, content.serves, tables
        )
        recipes.append(replace(recipe, nutrition=facts))
    return replace(book, recipes=tuple(recipes))


def badges(protein_g: float, fibre_g: float, badge_kcal: float) -> tuple[Badge, ...]:
    """Rule 6 badges from unrounded per-serving values and badge calories."""
    if badge_kcal <= 0:
        return ()
    found: list[Badge] = []
    protein_share = protein_g * KCAL_PER_G_PROTEIN / badge_kcal
    if protein_share >= HIGH_PROTEIN_SHARE and protein_g >= MIN_PROTEIN_G["high"]:
        found.append(Badge.HIGH_PROTEIN)
    elif protein_share >= SOURCE_PROTEIN_SHARE and protein_g >= MIN_PROTEIN_G["source"]:
        found.append(Badge.SOURCE_OF_PROTEIN)
    fibre_per_100_kcal = fibre_g * 100 / badge_kcal
    if fibre_per_100_kcal >= HIGH_FIBRE_PER_100_KCAL and fibre_g >= MIN_FIBRE_G["high"]:
        found.append(Badge.HIGH_FIBRE)
    elif (
        fibre_per_100_kcal >= SOURCE_FIBRE_PER_100_KCAL
        and fibre_g >= MIN_FIBRE_G["source"]
    ):
        found.append(Badge.SOURCE_OF_FIBRE)
    return tuple(found)


def _key(ingredient: Ingredient, amount: Amount) -> str:
    """The nutrients entry for a line: its own `nutrients` variant, or the id."""
    return amount.nutrients or ingredient.id


def _grams(
    ingredient: Ingredient, amount: Amount, weights: Mapping[tuple[str, Unit], float]
) -> float | None:
    """A variant uses its own unit weights when it has them, else the id's."""
    if amount.nutrients is not None:
        weight = grams(amount.nutrients, amount, weights)
        if weight is not None:
            return weight
    return grams(ingredient.id, amount, weights)


def _absorbed(fat_g_per_serving: float) -> float:
    """Frying fat counts only what the food soaks up (rule 6)."""
    if fat_g_per_serving > FRYING_FAT_THRESHOLD_G:
        return FRYING_FAT_ABSORBED_G
    return fat_g_per_serving


def _round_kcal(value: float) -> int:
    return int(5 * round(value / 5))


def _round_grams(value: float) -> float:
    return round(value, 1) if value < 10 else float(round(value))


def _parse_nutrients(raw: bytes, problems: list[str]) -> dict[str, Nutrients]:
    rows = _rows(raw, "nutrients", "nutrients file", problems)
    found: dict[str, Nutrients] = {}
    for number, row in enumerate(rows, start=1):
        where = f"nutrients #{number}"
        unknown = set(row) - NUTRIENTS_ENTRY_FIELDS
        if unknown:
            problems.append(f"{where}: unknown fields {sorted(unknown)}")
        ingredient_id = row.get("id")
        if not isinstance(ingredient_id, str) or not ingredient_id:
            problems.append(f"{where}: id must be text")
            continue
        where = f"nutrients {ingredient_id!r}"
        if ingredient_id in found:
            problems.append(f"{where}: listed twice")
        if type(row.get("fdc_id")) is not int:
            problems.append(f"{where}: fdc_id must be a whole number")
        if row.get("state") not in STATES:
            problems.append(f"{where}: state must be one of {sorted(STATES)}")
        if "proxy" in row and type(row["proxy"]) is not bool:
            problems.append(f"{where}: proxy must be true or false")
        for field in NOTE_FIELDS:
            note = row.get(field, "-")
            if not isinstance(note, str) or not note.strip():
                problems.append(f"{where}: {field} must be text")
        if (row.get("proxy") is True) != ("proxy_reason" in row):
            problems.append(f"{where}: proxy = true and proxy_reason go together")
        values: list[float] = []
        for field in NUTRIENT_FIELDS:
            value = row.get(field, 0 if field != "kcal" else None)
            if type(value) not in {int, float} or value < 0:  # type: ignore[operator]
                problems.append(f"{where}: {field} must be a number of 0 or more")
                value = 0
            values.append(float(value))  # type: ignore[arg-type]
        kcal, protein, carbs, fat, fibre, sugar = values
        if protein + carbs + fat > 100.5:
            problems.append(f"{where}: protein, carbs and fat add up to over 100 g")
        edible = row.get("edible", 1.0)
        if type(edible) not in {int, float} or not 0 < edible <= 1:  # type: ignore[operator]
            problems.append(f"{where}: edible must be above 0 and at most 1")
            edible = 1.0
        variant_of = row.get("variant_of")
        if variant_of is not None and (
            not isinstance(variant_of, str) or not variant_of
        ):
            problems.append(f"{where}: variant_of must be text")
            variant_of = None
        iron = row.get("iron_mg")
        if iron is not None and (type(iron) not in {int, float} or iron < 0):  # type: ignore[operator]
            problems.append(f"{where}: iron_mg must be a number of 0 or more")
            iron = None
        found[ingredient_id] = Nutrients(
            kcal,
            protein,
            carbs,
            fat,
            fibre,
            sugar,
            float(edible),  # type: ignore[arg-type]
            variant_of,
            None if iron is None else float(iron),  # type: ignore[arg-type]
        )
    return found


def _parse_weights(raw: bytes, problems: list[str]) -> dict[tuple[str, Unit], float]:
    rows = _rows(raw, "weight", "unit weights file", problems)
    found: dict[tuple[str, Unit], float] = {}
    for number, row in enumerate(rows, start=1):
        where = f"weight #{number}"
        unknown = set(row) - WEIGHT_ENTRY_FIELDS
        if unknown:
            problems.append(f"{where}: unknown fields {sorted(unknown)}")
        ingredient_id, unit, weight = row.get("id"), row.get("unit"), row.get("grams")
        if not isinstance(ingredient_id, str) or not ingredient_id:
            problems.append(f"{where}: id must be text")
            continue
        try:
            parsed_unit = Unit(str(unit))
        except ValueError:
            problems.append(f"{where}: unknown unit {unit!r}")
            continue
        if parsed_unit in MASS_GRAMS:
            problems.append(f"{where}: {parsed_unit} needs no weight")
            continue
        if type(weight) not in {int, float} or not weight > 0:  # type: ignore[operator]
            problems.append(f"{where}: grams must be a number above 0")
            continue
        key = (ingredient_id, parsed_unit)
        if key in found:
            problems.append(f"{where}: {ingredient_id!r} in {unit} is listed twice")
        found[key] = float(weight)  # type: ignore[arg-type]
    return found


def _rows(
    raw: bytes, table: str, name: str, problems: list[str]
) -> list[dict[str, object]]:
    try:
        data = tomllib.loads(raw.decode())
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        problems.append(f"{name} is not valid TOML: {error}")
        return []
    if set(data) - {table}:
        problems.append(f"{name}: only [[{table}]] tables are allowed")
    rows = data.get(table, [])
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        problems.append(f"{name}: [[{table}]] must be a list of tables")
        return []
    return rows
