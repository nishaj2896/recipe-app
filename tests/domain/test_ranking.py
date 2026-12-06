from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

import pytest

from recipe_app.domain.catalog import Diet, parse_catalog
from recipe_app.domain.food_rules import LIGHTER_CARBS_BELOW_G
from recipe_app.domain.matching import WAIT_DEMOTION, resolve_pantry
from recipe_app.domain.nutrition_facts import Badge, NutritionFacts
from recipe_app.domain.ranking import Ranking, SearchFilters, rank
from recipe_app.domain.recipe import PlanAhead, Recipe, build_recipe
from recipe_app.domain.tags import Allergen, Course, Mood, Weather
from tests.domain.factories import catalog, category, ingredient

CATALOG = parse_catalog(
    catalog(
        category(),
        ingredient(),
        ingredient(id="toor-dal", name="Toor dal"),
        ingredient(id="rice", name="Rice"),
        ingredient(id="peas", name="Peas", **{"class": "B"}),
        ingredient(id="spinach", name="Spinach", **{"class": "B"}),
        ingredient(id="egg", name="Egg", diet="egg"),
        ingredient(id="chicken", name="Chicken", diet="non_veg"),
        ingredient(id="tomato", name="Tomato", **{"class": "S"}, kind="fresh"),
        ingredient(id="salt", name="Salt", **{"class": "S"}, kind="pantry"),
        ingredient(
            id="ghee", name="Ghee", **{"class": "S"}, kind="pantry", diet="vegetarian"
        ),
        ingredient(id="peanuts", name="Peanuts", allergens=["peanuts"]),
        ingredient(id="rolled-oats", name="Rolled oats", allergens=["gluten"]),
        ingredient(id="wheat-flour", name="Wheat flour", allergens=["gluten"]),
        ingredient(id="onion", name="Onion", **{"class": "B"}, jain=False),
        ingredient(
            id="spring-onions", name="Spring onions", **{"class": "B"}, jain=False
        ),
        ingredient(
            id="ginger-garlic-paste",
            name="Ginger-garlic paste",
            **{"class": "S"},
            kind="pantry",
            jain=False,
        ),
    )
)


def recipe(
    number: int,
    ingredient_ids: Sequence[str],
    total_minutes: int = 30,
    **tags: object,
) -> Recipe:
    """A recipe whose id ends in `number`, so tests can predict id order."""
    return build_recipe(
        id=UUID(int=number),
        name=f"Recipe {number}",
        prep_minutes=0,
        cook_minutes=total_minutes,
        ingredient_ids=ingredient_ids,
        catalog=CATALOG,
        tags=tags,
    )


def ranked(
    recipes: Sequence[Recipe],
    have: Sequence[str] = ("potato",),
    filters: SearchFilters | None = None,
) -> Ranking:
    pantry = resolve_pantry(ingredient_ids=have, excluded_staples=(), catalog=CATALOG)
    return rank(recipes, pantry, filters or SearchFilters())


def scored_ids(ranking: Ranking) -> list[int]:
    return [match.recipe.id.int for match in ranking.scored]


def all_staples_ids(ranking: Ranking) -> list[int]:
    return [match.recipe.id.int for match in ranking.all_staples]


def test_potato_trap() -> None:
    """A curry matching 3.5 of 4.0 core weight outranks a fully matched potato."""
    single_potato = recipe(1, ["potato", "salt"])
    curry = recipe(2, ["potato", "toor-dal", "rice", "peas", "spinach", "tomato"])

    ranking = ranked([single_potato, curry], ["potato", "toor-dal", "rice", "peas"])

    assert scored_ids(ranking) == [2, 1]
    assert [match.score_int for match in ranking.scored] == [571561, 301030]


def test_equal_scores_put_the_shorter_recipe_first() -> None:
    ranking = ranked([recipe(1, ["potato"], 45), recipe(2, ["potato"], 20)])

    assert scored_ids(ranking) == [2, 1]


def test_equal_scores_and_times_put_the_lower_id_first() -> None:
    ranking = ranked([recipe(2, ["potato"]), recipe(1, ["potato"])])

    assert scored_ids(ranking) == [1, 2]


def test_all_staples_tier_is_shortest_first_then_by_id() -> None:
    recipes = [
        recipe(3, ["tomato", "salt"], 20),
        recipe(2, ["tomato"], 10),
        recipe(1, ["salt"], 20),
    ]

    assert all_staples_ids(ranked(recipes)) == [2, 1, 3]


def test_recipes_without_a_match_are_left_out() -> None:
    ranking = ranked([recipe(1, ["chicken"]), recipe(2, ["potato"])])

    assert scored_ids(ranking) == [2]
    assert all_staples_ids(ranking) == []


@pytest.mark.parametrize(
    ("diet", "expected"),
    [
        pytest.param(Diet.VEGAN, [], id="vegan"),
        pytest.param(Diet.VEGETARIAN, [], id="vegetarian"),
        pytest.param(Diet.EGG, [1], id="egg"),
        pytest.param(Diet.NON_VEG, [1, 2], id="non-veg"),
        pytest.param(None, [1, 2], id="no-diet-filter"),
    ],
)
def test_diet_filter(diet: Diet | None, expected: list[int]) -> None:
    """ADR-0002 rule 6: an egg curry is never shown to a vegetarian."""
    egg_curry = recipe(1, ["potato", "egg"])
    chicken_curry = recipe(2, ["potato", "chicken"])

    ranking = ranked([egg_curry, chicken_curry], filters=SearchFilters(diet=diet))

    assert scored_ids(ranking) == expected


def test_vegan_search_never_shows_assumed_ghee() -> None:
    """ADR-0002 rule 6: an assumed staple still sets the recipe's diet."""
    dal = recipe(1, ["toor-dal", "ghee"])

    ranking = ranked([dal], ["toor-dal"], SearchFilters(diet=Diet.VEGAN))

    assert scored_ids(ranking) == []


def test_max_total_minutes_keeps_the_boundary() -> None:
    recipes = [recipe(1, ["potato"], 30), recipe(2, ["potato"], 31)]

    ranking = ranked(recipes, filters=SearchFilters(max_total_minutes=30))

    assert scored_ids(ranking) == [1]


def test_hidden_recipes_leave_both_tiers() -> None:
    recipes = [recipe(1, ["potato"]), recipe(2, ["tomato"]), recipe(3, ["potato"])]
    filters = SearchFilters(hidden_recipe_ids=frozenset({UUID(int=1), UUID(int=2)}))

    ranking = ranked(recipes, filters=filters)

    assert scored_ids(ranking) == [3]
    assert all_staples_ids(ranking) == []


def test_input_order_does_not_change_the_result() -> None:
    recipes = [
        recipe(1, ["potato", "peas"], 40),
        recipe(2, ["potato"], 20),
        recipe(3, ["potato"], 20),
        recipe(4, ["tomato"], 15),
        recipe(5, ["salt"], 15),
    ]

    assert ranked(recipes) == ranked(list(reversed(recipes)))


def test_min_total_minutes_keeps_the_boundary() -> None:
    recipes = [recipe(1, ["potato"], 60), recipe(2, ["potato"], 61)]

    ranking = ranked(recipes, filters=SearchFilters(min_total_minutes=61))

    assert scored_ids(ranking) == [2]


def test_jain_leaves_out_onion_and_meat() -> None:
    """ADR-0012 rule 4: Jain is vegetarian or vegan with no onion."""
    recipes = [
        recipe(1, ["potato"]),
        recipe(2, ["potato", "onion"]),
        recipe(3, ["potato", "chicken"]),
    ]

    ranking = ranked(recipes, filters=SearchFilters(jain=True))

    assert scored_ids(ranking) == [1]


def test_an_avoided_allergen_removes_the_recipe_from_both_tiers() -> None:
    recipes = [recipe(1, ["potato", "peanuts"]), recipe(2, ["potato"])]
    filters = SearchFilters(avoid_allergens=frozenset({Allergen.PEANUTS}))

    assert scored_ids(ranked(recipes, filters=filters)) == [2]


def test_gluten_from_oats_alone_keeps_the_gluten_free_rule() -> None:
    oats = recipe(1, ["rolled-oats", "peas"])
    oats_and_wheat = recipe(2, ["rolled-oats", "wheat-flour"])
    gluten_free = SearchFilters(avoid_allergens=frozenset({Allergen.GLUTEN}))

    # Gluten-free oats can stand in for the first (ADR-0012 rule 18).
    assert oats.gluten_only_from_oats
    assert not oats_and_wheat.gluten_only_from_oats
    assert Allergen.GLUTEN in oats.allergens
    shown = ranked([oats, oats_and_wheat], have=["rolled-oats"], filters=gluten_free)
    assert scored_ids(shown) == [1]


def test_oats_do_not_excuse_another_avoided_allergen() -> None:
    oats_and_peanuts = recipe(1, ["rolled-oats", "peanuts"])
    filters = SearchFilters(
        avoid_allergens=frozenset({Allergen.GLUTEN, Allergen.PEANUTS})
    )

    shown = ranked([oats_and_peanuts], have=["rolled-oats"], filters=filters)
    assert scored_ids(shown) == []


def test_an_avoided_ingredient_counts_even_as_an_assumed_staple() -> None:
    recipes = [recipe(1, ["potato", "tomato"]), recipe(2, ["salt"])]
    filters = SearchFilters(avoid_ingredient_ids=frozenset({"tomato", "salt"}))

    ranking = ranked(recipes, filters=filters)

    assert scored_ids(ranking) == []
    assert all_staples_ids(ranking) == []


def _with_badges(number: int, *badges: Badge) -> Recipe:
    facts = NutritionFacts(
        kcal=400,
        protein_g=25,
        carbs_g=40,
        fat_g=10,
        fibre_g=9,
        sugar_g=3,
        badges=badges,
    )
    return replace(recipe(number, ["potato"]), nutrition=facts)


def test_badge_filters_keep_only_recipes_that_earn_the_badge() -> None:
    """ADR-0020 rule 7; "Source of" badges don't count, and nor does a recipe
    with no nutrition yet."""
    recipes = [
        _with_badges(1, Badge.HIGH_PROTEIN, Badge.HIGH_FIBRE),
        _with_badges(2, Badge.HIGH_PROTEIN, Badge.SOURCE_OF_FIBRE),
        _with_badges(3, Badge.SOURCE_OF_PROTEIN, Badge.HIGH_FIBRE),
        recipe(4, ["potato"]),
    ]

    def kept(**on: bool) -> list[int]:
        return scored_ids(ranked(recipes, filters=SearchFilters(**on)))  # type: ignore[arg-type]

    assert kept() == [1, 2, 3, 4]
    assert kept(high_protein=True) == [1, 2]
    assert kept(high_fibre=True) == [1, 3]
    assert kept(high_protein=True, high_fibre=True) == [1]


def _with_nutrition(number: int, carbs_g: float, *, iron_rich: bool) -> Recipe:
    facts = NutritionFacts(
        kcal=400,
        protein_g=10,
        carbs_g=carbs_g,
        fat_g=10,
        fibre_g=4,
        sugar_g=3,
        badges=(),
        iron_rich=iron_rich,
    )
    return replace(recipe(number, ["potato"]), nutrition=facts)


def test_lighter_carbs_keeps_recipes_under_the_bar() -> None:
    """ADR-0012 rule 15: under 30 g a serving; 30 g itself is out, and so is a
    recipe with no nutrition yet."""
    recipes = [
        _with_nutrition(1, 29.9, iron_rich=False),
        _with_nutrition(2, LIGHTER_CARBS_BELOW_G, iron_rich=False),
        _with_nutrition(3, 12, iron_rich=False),
        recipe(4, ["potato"]),
    ]

    kept = scored_ids(ranked(recipes, filters=SearchFilters(lighter_carbs=True)))

    assert kept == [1, 3]


def test_iron_rich_keeps_only_iron_rich_recipes() -> None:
    """ADR-0020 rule 9; a recipe with no nutrition yet is never iron-rich."""
    recipes = [
        _with_nutrition(1, 50, iron_rich=True),
        _with_nutrition(2, 50, iron_rich=False),
        recipe(3, ["potato"]),
    ]

    kept = scored_ids(ranked(recipes, filters=SearchFilters(iron_rich=True)))

    assert kept == [1]


def test_no_onion_garlic_drops_any_allium_even_an_assumed_staple() -> None:
    recipes = [
        recipe(1, ["potato", "onion"]),
        recipe(2, ["potato", "spring-onions"]),
        recipe(3, ["potato", "ginger-garlic-paste"]),
        recipe(4, ["potato", "tomato"]),
    ]

    ranking = ranked(recipes, filters=SearchFilters(no_onion_garlic=True))

    assert scored_ids(ranking) == [4]


def test_courses_keep_any_of_them_and_moods_only_lead() -> None:
    """ADR-0012 rules 5 and 19: a course filters; a mood never hides a recipe."""
    recipes = [
        recipe(3, ["potato"], courses=["mains"], moods=["creamy"]),
        recipe(1, ["potato"], courses=["mains"], moods=["spicy"]),
        recipe(2, ["potato"], courses=["sides"], moods=["tangy"]),
        recipe(4, ["potato"]),
    ]
    filters = SearchFilters(
        courses=frozenset({Course.MAINS, Course.SIDES}),
        moods=frozenset({Mood.SPICY, Mood.TANGY}),
    )

    ranking = ranked(recipes, filters=filters)

    assert scored_ids(ranking) == [1, 2, 3]
    assert [m.in_mood for m in ranking.scored] == [True, True, False]


def test_weather_moves_recipes_forward_and_never_removes_one() -> None:
    recipes = [
        recipe(1, ["potato"]),
        recipe(2, ["potato"], weather=["rainy-day-cosy"]),
        recipe(3, ["tomato"]),
        recipe(4, ["tomato"], weather=["warming", "rainy-day-cosy"]),
    ]
    filters = SearchFilters(weather=frozenset({Weather.RAINY_DAY_COSY}))

    ranking = ranked(recipes, filters=filters)

    assert scored_ids(ranking) == [2, 1]
    assert all_staples_ids(ranking) == [4, 3]
    assert [m.weather_fit for m in ranking.scored] == [True, False]


def test_fit_comes_before_pantry_match() -> None:
    """ADR-0012 rules 6 and 19: spicy and tangy beats spicy and rainy, which
    beats only spicy, even with a lower score; with the same fit, the pantry
    match decides.
    """
    both = recipe(1, ["potato", "rice", "peas"], moods=["spicy", "tangy"])
    spicy = recipe(2, ["potato"], moods=["spicy"])
    spicy_rainy = recipe(3, ["potato", "rice"], moods=["spicy"], weather=["warming"])
    spicy_full = recipe(4, ["potato", "rice"], moods=["spicy"])
    filters = SearchFilters(
        moods=frozenset({Mood.SPICY, Mood.TANGY}),
        weather=frozenset({Weather.WARMING}),
    )

    ranking = ranked([spicy, spicy_full, spicy_rainy, both], ["potato"], filters)

    assert scored_ids(ranking) == [1, 3, 2, 4]
    assert [m.fit for m in ranking.scored] == [4, 3, 2, 2]


def test_a_mood_outranks_a_weather_and_a_better_match() -> None:
    """ADR-0012 rule 19: every recipe in a picked mood comes before every
    recipe outside it, so the deck can say where the mood ends."""
    rainy = recipe(1, ["potato"], moods=["creamy"], weather=["warming"])
    spicy = recipe(2, ["potato", "rice", "peas"], moods=["spicy"])
    filters = SearchFilters(
        moods=frozenset({Mood.SPICY}), weather=frozenset({Weather.WARMING})
    )

    ranking = ranked([rainy, spicy], ["potato"], filters)

    assert scored_ids(ranking) == [2, 1]
    assert [m.in_mood for m in ranking.scored] == [True, False]


def test_with_nothing_picked_every_fit_is_zero() -> None:
    recipes = [recipe(1, ["potato"], moods=["spicy"], weather=["warming"])]

    [match] = ranked(recipes).scored

    assert (match.fit, match.weather_fit) == (0, False)


def waiting(number: int, wait_minutes: int, total_minutes: int = 20) -> Recipe:
    """A recipe with a plan-ahead wait (ADR-0009)."""
    return replace(
        recipe(number, ["potato"], total_minutes),
        plan_ahead=PlanAhead(wait_minutes=wait_minutes, note="chill it"),
    )


def test_a_timed_deck_hides_waits_of_four_hours_or_more() -> None:
    """ADR-0009 rule 6: an overnight wait can't be cooked tonight."""
    recipes = [recipe(1, ["potato"]), waiting(2, 240), waiting(3, 480)]

    timed = ranked(recipes, filters=SearchFilters(max_total_minutes=30))
    untimed = ranked(recipes)

    assert scored_ids(timed) == [1]
    assert sorted(scored_ids(untimed)) == [1, 2, 3]


def test_a_timed_deck_puts_shorter_waits_below_every_other_recipe() -> None:
    """A 1 to 3 hour wait stays, below even a worse match or a worse fit."""
    plain = recipe(1, ["potato", "toor-dal"], 30)
    chilled = waiting(2, 239, 10)

    ranking = ranked([plain, chilled], filters=SearchFilters(max_total_minutes=30))

    assert scored_ids(ranking) == [1, 2]
    assert ranked([plain, chilled]).scored[0].recipe.id.int == 2


def test_the_wait_demotion_outranks_any_mood_fit() -> None:
    plain = recipe(1, ["potato"], moods=["comforting"])
    chilled = replace(
        recipe(2, ["potato"], moods=["comforting", "spicy", "hearty"]),
        plan_ahead=PlanAhead(wait_minutes=60, note="chill it"),
    )
    filters = SearchFilters(
        max_total_minutes=30,
        moods=frozenset({Mood.COMFORTING, Mood.SPICY, Mood.HEARTY}),
    )

    assert scored_ids(ranked([chilled, plain], filters=filters)) == [1, 2]


def test_the_wait_demotion_outweighs_every_mood_and_weather_fit() -> None:
    """ADR-0009 rule 6: a waiting recipe ranks below all others, whatever matches."""
    assert len(Mood) + 1 < WAIT_DEMOTION
