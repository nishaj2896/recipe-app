"""Nutrition per serving from the main ingredients (ADR-0020)."""

import pytest

from recipe_app.domain.catalog import Diet, Ingredient, IngredientClass
from recipe_app.domain.content import Amount
from recipe_app.domain.nutrition import (
    Badge,
    NutritionError,
    badges,
    counts,
    grams,
    missing_data,
    nutrition_facts,
    parse_nutrition,
)
from recipe_app.domain.units import Unit


def ingredient(ingredient_id: str, category: str = "vegetables") -> Ingredient:
    return Ingredient(
        id=ingredient_id,
        name=ingredient_id.title(),
        ingredient_class=IngredientClass.MAIN,
        kind=None,
        diet=Diet.VEGAN,
        category=category,
        search_terms=(),
        retired=False,
    )


NUTRIENTS = b"""
[[nutrients]]
id = "dal"
fdc_id = 1
state = "dry"
kcal = 350
protein_g = 22
carbs_g = 60
fat_g = 1.5
fibre_g = 15
sugar_g = 2

[[nutrients]]
id = "oil"
fdc_id = 2
state = "as-sold"
kcal = 884
fat_g = 100

[[nutrients]]
id = "ghee"
fdc_id = 3
state = "as-sold"
kcal = 876
fat_g = 99.5

[[nutrients]]
id = "chicken"
fdc_id = 4
state = "raw"
kcal = 200
protein_g = 20
carbs_g = 0
fat_g = 13
edible = 0.5
"""
WEIGHTS = b"""
[[weight]]
id = "dal"
unit = "cup"
grams = 200

[[weight]]
id = "oil"
unit = "tbsp"
grams = 13.6

[[weight]]
id = "ghee"
unit = "tbsp"
grams = 13
"""
TABLES = parse_nutrition(NUTRIENTS, WEIGHTS)
DAL = ingredient("dal", "dals-and-pulses")
OIL = ingredient("oil", "oils-and-fats")
GHEE = ingredient("ghee", "dairy-and-eggs")
CHICKEN = ingredient("chicken", "meat-and-poultry")
HING = ingredient("hing", "spices-and-seasonings")


def test_only_main_ingredients_count() -> None:
    assert counts(DAL)
    assert counts(GHEE)
    assert not counts(OIL)
    assert not counts(HING)
    assert not counts(ingredient("baking-soda", "flours-and-baking"))


def test_mass_needs_no_weight_and_other_units_use_the_table() -> None:
    assert grams("dal", Amount(1.5, Unit.KG), TABLES.weights) == 1500
    assert grams("dal", Amount(0.5, Unit.CUP), TABLES.weights) == 100
    assert grams("dal", Amount(1, Unit.TBSP), TABLES.weights) is None


def test_per_serving_numbers_leave_out_oil_and_spices() -> None:
    facts = nutrition_facts(
        [DAL, OIL, HING],
        [Amount(1, Unit.CUP), Amount(2, Unit.TBSP), Amount(0.25, Unit.TSP)],
        2,
        TABLES,
    )
    # 200 g of dal over two servings; the oil and the hing add nothing shown.
    assert (facts.kcal, facts.protein_g, facts.fibre_g, facts.fat_g) == (
        350,
        22.0,
        15.0,
        1.5,
    )
    assert facts.sugar_g == 2.0


def test_to_taste_lines_are_skipped() -> None:
    facts = nutrition_facts([DAL, OIL], [Amount(1, Unit.CUP), None], 2, TABLES)
    assert facts.kcal == 350


def test_badge_calories_include_oil() -> None:
    plain = nutrition_facts([DAL], [Amount(1, Unit.CUP)], 2, TABLES)
    oily = nutrition_facts(
        [DAL, OIL], [Amount(1, Unit.CUP), Amount(6, Unit.TBSP)], 2, TABLES
    )
    # 22 g protein is 25% of 350 kcal, but 15% once 3 tbsp of oil a serving count.
    assert Badge.HIGH_PROTEIN in plain.badges
    assert Badge.SOURCE_OF_PROTEIN in oily.badges
    assert oily.kcal == plain.kcal


def test_frying_oil_counts_as_two_tablespoons_a_serving() -> None:
    fried = nutrition_facts(
        [DAL, OIL], [Amount(1, Unit.CUP), Amount(40, Unit.TBSP)], 2, TABLES
    )
    capped = nutrition_facts(
        [DAL, OIL], [Amount(1, Unit.CUP), Amount(4, Unit.TBSP)], 2, TABLES
    )
    assert fried.badges == capped.badges


def test_frying_ghee_counts_as_two_tablespoons_a_serving() -> None:
    fried = nutrition_facts(
        [DAL, GHEE], [Amount(1, Unit.CUP), Amount(40, Unit.TBSP)], 2, TABLES
    )
    # 350 kcal of dal plus 2 tbsp (27.2 g) of ghee; 13 g ghee per tbsp in the table
    # only sets how much was written.
    assert fried.kcal == 590


def test_edible_share_takes_off_the_bone() -> None:
    facts = nutrition_facts([CHICKEN], [Amount(1, Unit.KG)], 4, TABLES)
    assert facts.protein_g == 25.0


def test_missing_data_is_reported_by_ingredient_and_unit() -> None:
    problems = missing_data(
        [DAL, ingredient("peas")], [Amount(2, Unit.TBSP), Amount(1, Unit.CUP)], TABLES
    )
    assert problems == [
        "no weight for 'dal' in tbsp",
        "no nutrients for 'peas'",
        "no weight for 'peas' in cup",
    ]
    with pytest.raises(NutritionError):
        nutrition_facts([DAL], [Amount(2, Unit.TBSP)], 1, TABLES)


@pytest.mark.parametrize(
    ("protein", "fibre", "kcal", "expected"),
    [
        (25, 0, 400, (Badge.HIGH_PROTEIN,)),
        (15, 0, 400, (Badge.SOURCE_OF_PROTEIN,)),
        (10, 0, 400, ()),
        (0, 12, 400, (Badge.HIGH_FIBRE,)),
        (0, 6, 400, (Badge.SOURCE_OF_FIBRE,)),
        # A salad passes the per-100 kcal tests but has too little to claim.
        (2, 2, 30, ()),
        (0, 0, 0, ()),
    ],
)
def test_badges_follow_the_thresholds(
    protein: float, fibre: float, kcal: float, expected: tuple[Badge, ...]
) -> None:
    assert badges(protein, fibre, kcal) == expected


@pytest.mark.parametrize(
    ("nutrients", "weights", "problem"),
    [
        (
            NUTRIENTS
            + b'\n[[nutrients]]\nid = "dal"\nfdc_id = 1\nstate = "dry"\nkcal = 1\n',
            b"",
            "listed twice",
        ),
        (
            b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "fried"\nkcal = 1\n',
            b"",
            "state must be",
        ),
        (b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "raw"\n', b"", "kcal must be"),
        (
            b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "raw"\n'
            b"kcal = 1\nedible = 0\n",
            b"",
            "edible must be",
        ),
        (b"", b'[[weight]]\nid = "x"\nunit = "g"\ngrams = 1\n', "needs no weight"),
        (b"", b'[[weight]]\nid = "x"\nunit = "inch"\ngrams = 1\n', "unknown unit"),
        (b"", b'[[weight]]\nid = "x"\nunit = "cup"\ngrams = 0\n', "grams must be"),
    ],
)
def test_bad_rows_are_reported(nutrients: bytes, weights: bytes, problem: str) -> None:
    with pytest.raises(NutritionError) as error:
        parse_nutrition(nutrients, weights)
    assert any(problem in message for message in error.value.problems)
