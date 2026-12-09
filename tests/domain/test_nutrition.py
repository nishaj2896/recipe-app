"""Nutrition per serving from the main ingredients (ADR-0020)."""

import pytest

from recipe_app.domain.catalog import Diet, Ingredient, IngredientClass
from recipe_app.domain.content import Amount
from recipe_app.domain.nutrition import (
    NutritionError,
    badges,
    counts,
    grams,
    iron_mg,
    is_iron_rich,
    missing_data,
    nutrition_facts,
    parse_nutrition,
)
from recipe_app.domain.nutrition_facts import Badge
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
iron_mg = 7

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
iron_mg = 1

[[nutrients]]
id = "chicken-breast"
variant_of = "chicken"
fdc_id = 5
state = "raw"
kcal = 120
protein_g = 22
fat_g = 3

[[nutrients]]
id = "butter"
fdc_id = 6
state = "as-sold"
kcal = 717
protein_g = 1
fat_g = 81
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

[[weight]]
id = "butter"
unit = "tbsp"
grams = 14

[[weight]]
id = "chicken"
unit = "piece"
grams = 150

[[weight]]
id = "chicken-breast"
unit = "piece"
grams = 200
"""
TABLES = parse_nutrition(NUTRIENTS, WEIGHTS)
DAL = ingredient("dal", "dals-and-pulses")
OIL = ingredient("oil", "oils-and-fats")
GHEE = ingredient("ghee", "dairy-and-eggs")
CHICKEN = ingredient("chicken", "meat-and-poultry")
HING = ingredient("hing", "spices-and-seasonings")
BUTTER = ingredient("butter", "dairy-and-eggs")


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


def test_butter_is_never_capped_because_a_sauce_is_eaten() -> None:
    sauce = nutrition_facts([BUTTER], [Amount(8, Unit.TBSP)], 2, TABLES)
    # 4 tbsp of 14 g a serving at 717 kcal per 100 g, all of it counted.
    assert sauce.kcal == 400


def test_a_line_can_use_a_variant_of_its_ingredient() -> None:
    boneless = nutrition_facts(
        [CHICKEN], [Amount(1, Unit.KG, nutrients="chicken-breast")], 4, TABLES
    )
    assert boneless.protein_g == 55.0
    # Its own unit weight first, the catalog id's when it has none.
    piece = nutrition_facts(
        [CHICKEN], [Amount(1, Unit.PIECE, nutrients="chicken-breast")], 1, TABLES
    )
    assert piece.protein_g == 44.0


def test_a_variant_must_belong_to_the_line_ingredient() -> None:
    assert missing_data(
        [DAL], [Amount(1, Unit.CUP, nutrients="chicken-breast")], TABLES
    ) == ["'chicken-breast' is not a variant of 'dal'"]
    assert missing_data(
        [CHICKEN], [Amount(1, Unit.KG, nutrients="chicken-wing")], TABLES
    ) == ["no nutrients for 'chicken-wing'"]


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
        (
            b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "raw"\n'
            b"kcal = 1\nvariant_of = 2\n",
            b"",
            "variant_of must be text",
        ),
        (
            b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "raw"\n'
            b"kcal = 1\nproxy = true\n",
            b"",
            "proxy = true and proxy_reason go together",
        ),
        (
            b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "raw"\n'
            b'kcal = 1\nproxy_reason = "closest record: y"\n',
            b"",
            "proxy = true and proxy_reason go together",
        ),
        (
            b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "raw"\n'
            b'kcal = 1\nfdc_name = " "\n',
            b"",
            "fdc_name must be text",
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


def test_iron_per_serving_counts_the_main_ingredients() -> None:
    # 1 cup dal (200 g x 7 mg) and 1 piece chicken (150 g x 0.5 edible x 1 mg),
    # over 2 servings; the oil and the hing don't count.
    iron = iron_mg(
        [DAL, CHICKEN, OIL, HING],
        [
            Amount(1, Unit.CUP),
            Amount(1, Unit.PIECE),
            Amount(1, Unit.TBSP),
            Amount(1, Unit.PINCH),
        ],
        2,
        TABLES,
    )

    assert iron == pytest.approx((14 + 0.75) / 2)


def test_iron_is_unknown_when_a_counted_entry_has_none() -> None:
    assert iron_mg([BUTTER], [Amount(1, Unit.TBSP)], 1, TABLES) is None


@pytest.mark.parametrize(
    ("iron", "kcal", "rich"),
    [
        (4.2, 420, True),
        (4.1, 200, False),
        (5.0, 501, False),
        (5.0, 0, False),
    ],
)
def test_iron_rich_needs_both_the_amount_and_the_density(
    iron: float, kcal: float, rich: bool
) -> None:
    assert is_iron_rich(iron, kcal) is rich


def test_iron_must_not_be_negative() -> None:
    nutrients = (
        b'[[nutrients]]\nid = "x"\nfdc_id = 1\nstate = "raw"\nkcal = 1\niron_mg = -1\n'
    )
    with pytest.raises(NutritionError) as error:
        parse_nutrition(nutrients, b"")
    assert any("iron_mg must be" in message for message in error.value.problems)
