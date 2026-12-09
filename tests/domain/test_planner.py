"""ADR-0023: the week planner's plates, scores and rules."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from uuid import UUID

import pytest

from recipe_app.domain.catalog import parse_catalog
from recipe_app.domain.matching import resolve_pantry
from recipe_app.domain.nutrition_facts import Badge, NutritionFacts
from recipe_app.domain.planner import (
    ALTERNATIVES,
    MAX_DAYS,
    PHULKA_ID,
    STEAMED_RICE_ID,
    WEIGHTS,
    Goal,
    KeptPlate,
    MainProtein,
    PlanRequest,
    Plate,
    PlateKind,
    ReasonKind,
    SwapPart,
    alternatives,
    base_score,
    carb_kind,
    fits,
    goal_fit,
    is_complete,
    main_protein,
    plan_week,
    plates_for,
    reuse_score,
    wait_start,
)
from recipe_app.domain.recipe import PlanAhead, Recipe, RecipeTags, build_recipe
from recipe_app.domain.tags import Course, Cuisine
from tests.domain.factories import catalog, category, ingredient

CATALOG = parse_catalog(
    catalog(
        category(),
        category(id="meat-and-poultry", name="Meat", position=20),
        category(id="fish-and-seafood", name="Fish", position=30),
        category(id="tofu-and-plant-proteins", name="Tofu", position=40),
        category(id="dals-and-pulses", name="Dals", position=50),
        category(id="dairy-and-eggs", name="Dairy", position=60),
        category(id="rice-and-grains", name="Rice", position=70),
        category(id="pasta-and-noodles", name="Pasta", position=80),
        category(id="bread-bakery-and-snacks", name="Bread", position=90),
        category(id="spices", name="Spices", position=100),
        ingredient(),
        ingredient(id="cucumber", name="Cucumber"),
        ingredient(id="spinach", name="Spinach"),
        ingredient(id="okra", name="Okra"),
        ingredient(
            id="chicken-thigh",
            name="Chicken thigh",
            diet="non_veg",
            category="meat-and-poultry",
        ),
        ingredient(
            id="country-chicken",
            name="Country chicken",
            diet="non_veg",
            category="meat-and-poultry",
        ),
        ingredient(
            id="mutton", name="Mutton", diet="non_veg", category="meat-and-poultry"
        ),
        ingredient(
            id="prawns", name="Prawns", diet="non_veg", category="fish-and-seafood"
        ),
        ingredient(id="egg", name="Egg", diet="egg", category="dairy-and-eggs"),
        ingredient(
            id="egg-noodles",
            name="Egg noodles",
            diet="egg",
            category="pasta-and-noodles",
        ),
        ingredient(
            id="paneer", name="Paneer", diet="vegetarian", category="dairy-and-eggs"
        ),
        ingredient(id="tofu", name="Tofu", category="tofu-and-plant-proteins"),
        ingredient(id="toor-dal", name="Toor dal", category="dals-and-pulses"),
        ingredient(id="rice", name="Rice", category="rice-and-grains"),
        ingredient(id="atta", name="Atta", category="rice-and-grains"),
        ingredient(id="pasta", name="Pasta", category="pasta-and-noodles"),
        ingredient(
            id="breadcrumbs", name="Breadcrumbs", category="bread-bakery-and-snacks"
        ),
        ingredient(
            id="salt", name="Salt", **{"class": "S"}, kind="pantry", category="spices"
        ),
    )
)

MON = date(2026, 12, 7)
WEEK = tuple(MON + timedelta(days=n) for n in range(7))


def dish(
    number: int,
    ingredient_ids: Sequence[str] = ("potato",),
    *,
    cuisine: Cuisine = Cuisine.NORTH_INDIAN,
    courses: Sequence[Course] = (Course.MAINS,),
    pairs: Sequence[int] = (),
    name: str | None = None,
    protein: float = 10.0,
    kcal: int = 400,
    carbs: float = 40.0,
    badges: Sequence[Badge] = (),
    minutes: int = 30,
    wait: int | None = None,
) -> Recipe:
    """A recipe whose id ends in `number`, with nutrition and tags set."""
    recipe = build_recipe(
        id=UUID(int=number),
        name=name or f"Dish {number}",
        prep_minutes=0,
        cook_minutes=minutes,
        ingredient_ids=ingredient_ids,
        catalog=CATALOG,
    )
    return replace(
        recipe,
        tags=RecipeTags(
            cuisine=cuisine,
            courses=tuple(courses),
            pairs_with=tuple(UUID(int=p) for p in pairs),
        ),
        nutrition=NutritionFacts(
            kcal=kcal,
            protein_g=protein,
            carbs_g=carbs,
            fat_g=10.0,
            fibre_g=3.0,
            sugar_g=2.0,
            badges=tuple(badges),
        ),
        plan_ahead=None if wait is None else PlanAhead(wait, "soak overnight"),
    )


def carb(number: int, name: str = "Jeera Rice", **fields: object) -> Recipe:
    return dish(
        number,
        ("rice",),
        courses=(Course.RICE_BREADS,),
        name=name,
        protein=4.0,
        kcal=200,
        **fields,  # type: ignore[arg-type]
    )


def side(number: int, name: str = "Raita", **fields: object) -> Recipe:
    return dish(
        number,
        ("cucumber",),
        courses=(Course.SIDES,),
        name=name,
        protein=2.0,
        kcal=60,
        carbs=5.0,
        **fields,  # type: ignore[arg-type]
    )


def request(**fields: object) -> PlanRequest:
    have = fields.pop("have", ())
    pantry = resolve_pantry(
        ingredient_ids=have,  # type: ignore[arg-type]
        excluded_staples=(),
        catalog=CATALOG,
    )
    return PlanRequest(dates=fields.pop("dates", WEEK), pantry=pantry, **fields)  # type: ignore[arg-type]


def by_id(*recipes: Recipe) -> dict[UUID, Recipe]:
    return {r.id: r for r in recipes}


def names(plates: Sequence[Plate]) -> list[tuple[str, ...]]:
    return [tuple(p.name for p in plate.parts) for plate in plates]


# ---------------------------------------------------------------- rule 3


def test_a_plate_is_the_main_with_each_carb_and_fresh_side_from_its_pairs() -> None:
    main = dish(1, pairs=(2, 3, 4))
    rice, naan, raita = carb(2), carb(3, "Butter Naan"), side(4)
    plates = plates_for(main, by_id(main, rice, naan, raita))
    assert names(plates) == [
        ("Dish 1", "Jeera Rice", "Raita"),
        ("Dish 1", "Butter Naan", "Raita"),
        ("Dish 1", "Jeera Rice"),
        ("Dish 1", "Butter Naan"),
    ]
    assert all(p.kind is PlateKind.WITH_CARB for p in plates)


def test_pairings_from_another_cuisine_family_are_not_used() -> None:
    main = dish(1, pairs=(2, 3))
    garlic_bread = carb(2, "Garlic Bread", cuisine=Cuisine.ITALIAN)
    rice = carb(3, cuisine=Cuisine.SOUTH_INDIAN)
    assert names(plates_for(main, by_id(main, garlic_bread, rice))) == [
        ("Dish 1", "Jeera Rice")
    ]


def test_a_pairing_that_breaks_the_food_rules_is_not_found() -> None:
    main = dish(1, pairs=(2, 3))
    # The repository left pairing 3 out: it broke a food rule.
    assert names(plates_for(main, by_id(main, carb(2)))) == [("Dish 1", "Jeera Rice")]


@pytest.mark.parametrize(
    ("ingredient_ids", "courses", "complete"),
    [
        (("chicken-thigh", "pasta"), (Course.MAINS,), True),
        (("rice", "mutton"), (Course.MAINS, Course.RICE_BREADS), True),
        (("chicken-thigh", "rice"), (Course.MAINS,), True),
        (("chicken-thigh", "breadcrumbs"), (Course.MAINS,), False),
        (("chicken-thigh",), (Course.MAINS,), False),
    ],
)
def test_a_main_is_complete_only_when_it_carries_its_own_carb(
    ingredient_ids: tuple[str, ...], courses: tuple[Course, ...], complete: bool
) -> None:
    assert is_complete(dish(1, ingredient_ids, courses=courses)) is complete


def test_a_complete_main_gets_a_fresh_side_and_never_a_carb() -> None:
    main = dish(1, ("pasta",), cuisine=Cuisine.ITALIAN, pairs=(2, 3))
    bread = carb(2, "Garlic Bread", cuisine=Cuisine.ITALIAN)
    salad = side(3, "Caprese", cuisine=Cuisine.ITALIAN)
    plates = plates_for(main, by_id(main, bread, salad))
    assert names(plates) == [("Dish 1", "Caprese"), ("Dish 1",)]
    assert all(p.kind is PlateKind.COMPLETE for p in plates)


@pytest.mark.parametrize(
    ("cuisine", "everyday"),
    [
        (Cuisine.NORTH_INDIAN, PHULKA_ID),
        (Cuisine.STREET_FOOD, PHULKA_ID),
        (Cuisine.SOUTH_INDIAN, STEAMED_RICE_ID),
        (Cuisine.EAST_INDIAN, STEAMED_RICE_ID),
        (Cuisine.WEST_INDIAN, STEAMED_RICE_ID),
        (Cuisine.SOUTH_ASIAN, STEAMED_RICE_ID),
    ],
)
def test_an_indian_main_with_no_carb_pick_gets_the_everyday_carb(
    cuisine: Cuisine, everyday: UUID
) -> None:
    main = dish(1, ("toor-dal",), cuisine=cuisine)
    phulka = replace(carb(2, "Phulka"), id=PHULKA_ID)
    rice = replace(carb(3, "Steamed Rice"), id=STEAMED_RICE_ID)
    plates = plates_for(main, by_id(main, phulka, rice))
    assert [p.carb.id for p in plates if p.carb] == [everyday]


def test_the_other_everyday_carb_stands_in_when_the_food_rules_remove_one() -> None:
    # A gluten-free week has no phulka: a north Indian main gets steamed rice.
    main = dish(1, ("toor-dal",), cuisine=Cuisine.NORTH_INDIAN)
    rice = replace(carb(3, "Steamed Rice"), id=STEAMED_RICE_ID)
    plates = plates_for(main, by_id(main, rice))
    assert [p.carb.id for p in plates if p.carb] == [STEAMED_RICE_ID]


def test_the_everyday_carb_is_skipped_when_the_food_rules_leave_it_out() -> None:
    main = dish(1, ("toor-dal",))
    assert names(plates_for(main, by_id(main))) == [("Dish 1",)]


def test_another_main_with_no_carb_is_served_as_it_is() -> None:
    main = dish(1, ("mutton",), cuisine=Cuisine.FRENCH, pairs=(2,))
    salad = side(2, "Green Salad", cuisine=Cuisine.FRENCH)
    phulka = replace(carb(3, "Phulka"), id=PHULKA_ID)
    assert names(plates_for(main, by_id(main, salad, phulka))) == [
        ("Dish 1", "Green Salad"),
        ("Dish 1",),
    ]


# ---------------------------------------------------------------- rule 4


def test_plate_nutrition_adds_the_parts_and_time_is_the_longest_part() -> None:
    plate = Plate(
        main=dish(1, protein=20.0, kcal=400, minutes=45),
        carb=carb(2, minutes=25),
        side=side(3, minutes=10),
    )
    assert plate.protein_g == 26.0
    assert plate.kcal == 660
    assert plate.carbs_g == 85.0
    assert plate.total_minutes == 45


# ---------------------------------------------------------------- rule 10


@pytest.mark.parametrize(
    ("ingredient_ids", "protein"),
    [
        (("chicken-thigh", "prawns"), MainProtein.FISH),
        (("chicken-thigh", "egg"), MainProtein.CHICKEN),
        (("country-chicken", "egg"), MainProtein.CHICKEN),
        (("country-chicken", "mutton"), MainProtein.CHICKEN),
        (("mutton", "paneer"), MainProtein.MEAT),
        (("egg", "paneer"), MainProtein.EGG),
        (("egg-noodles", "tofu"), MainProtein.TOFU_SOYA),
        (("paneer", "toor-dal"), MainProtein.PANEER),
        (("toor-dal", "potato"), MainProtein.DAL),
        (("potato",), MainProtein.OTHER),
    ],
)
def test_main_protein_is_the_first_match_in_a_fixed_order(
    ingredient_ids: tuple[str, ...], protein: MainProtein
) -> None:
    assert main_protein(dish(1, ingredient_ids)) is protein


# ---------------------------------------------------------------- rule 7


def test_goal_fit() -> None:
    protein_main = dish(1, badges=(Badge.HIGH_PROTEIN,), kcal=380, carbs=20.0)
    plain = dish(2, kcal=380, carbs=20.0)
    assert goal_fit(Plate(protein_main), Goal.HIGH_PROTEIN)
    assert not goal_fit(Plate(plain), Goal.HIGH_PROTEIN)
    assert goal_fit(Plate(protein_main), Goal.LIGHTER_MEALS)
    assert not goal_fit(Plate(plain), Goal.LIGHTER_MEALS)
    # 380 + 200 kcal of rice is over 450.
    assert not goal_fit(Plate(protein_main, carb=carb(3)), Goal.LIGHTER_MEALS)
    assert goal_fit(Plate(plain), Goal.BALANCED_CARBS)
    assert not goal_fit(Plate(plain, carb=carb(3)), Goal.BALANCED_CARBS)
    assert not goal_fit(Plate(protein_main), Goal.NONE)


# ---------------------------------------------------------------- rule 8


def test_each_weight_adds_what_the_table_says() -> None:
    main = dish(1, ("okra", "potato"), badges=(Badge.HIGH_PROTEIN,))
    rice, raita = carb(2), side(3)
    bare = base_score(Plate(main), request())
    assert bare == 0.0
    assert base_score(Plate(main), request(goal=Goal.HIGH_PROTEIN)) == WEIGHTS.goal_fit
    half = base_score(Plate(main), request(have=("okra",)))
    assert half == pytest.approx(WEIGHTS.pantry * 0.5, abs=0.06)
    with_use_up = base_score(
        Plate(main), request(have=("okra",), use_up_ingredient_ids=frozenset({"okra"}))
    )
    assert with_use_up - half == WEIGHTS.use_up
    saved = request(saved_recipe_ids=frozenset({main.id, rice.id}))
    assert base_score(Plate(main), saved) == WEIGHTS.saved_main
    assert (
        base_score(Plate(main, carb=rice), saved)
        == WEIGHTS.saved_main + WEIGHTS.saved_side
    )
    assert base_score(Plate(main, side=raita), request()) == WEIGHTS.fresh_side


def test_reuse_counts_shared_fresh_items_up_to_the_cap() -> None:
    plate = Plate(dish(1, ("okra", "spinach", "cucumber", "salt")))
    other = Plate(dish(2, ("okra", "spinach", "cucumber", "salt")))
    one = Plate(dish(3, ("okra",)))
    assert reuse_score(plate, [one]) == WEIGHTS.reuse_each
    assert reuse_score(plate, [other]) == WEIGHTS.reuse_each * WEIGHTS.reuse_cap
    assert reuse_score(plate, []) == 0.0


# ---------------------------------------------------------------- rules 9 and 11


def slots(*plates: Plate | None) -> list[Plate | None]:
    return [*plates, *([None] * (7 - len(plates)))]


def test_no_recipe_twice() -> None:
    plate = Plate(dish(1))
    assert not fits(plate, 3, slots(plate), request())


def test_the_same_main_protein_not_on_two_days_in_a_row() -> None:
    chicken = Plate(dish(1, ("chicken-thigh",)))
    more = Plate(dish(2, ("chicken-thigh",)))
    assert not fits(more, 1, slots(chicken), request())
    assert fits(more, 2, slots(chicken), request())


def test_the_same_carb_not_on_two_days_in_a_row() -> None:
    rice = carb(9)
    monday = Plate(dish(1, ("mutton",)), carb=rice)
    tuesday = Plate(dish(2, ("paneer",)), carb=rice)
    assert not fits(tuesday, 1, slots(monday), request())
    assert fits(tuesday, 2, slots(monday), request())


def test_naan_at_most_twice_and_rice_at_most_three_times() -> None:
    proteins = ("mutton", "paneer", "toor-dal", "tofu", "egg", "prawns")
    naans = [carb(20 + n, f"Naan {n}") for n in range(3)]
    week = slots(
        Plate(dish(1, (proteins[0],)), carb=naans[0]),
        None,
        Plate(dish(2, (proteins[1],)), carb=naans[1]),
    )
    assert not fits(Plate(dish(3, (proteins[2],)), carb=naans[2]), 5, week, request())

    rices = [carb(30 + n, f"Rice {n}") for n in range(4)]
    week = slots(
        Plate(dish(1, (proteins[0],)), carb=rices[0]),
        None,
        Plate(dish(2, (proteins[1],)), carb=rices[1]),
        None,
        Plate(dish(3, (proteins[2],)), carb=rices[2]),
    )
    assert not fits(Plate(dish(4, (proteins[3],)), carb=rices[3]), 6, week, request())


def test_a_rice_main_counts_as_rice() -> None:
    biryani = dish(1, ("rice", "mutton"), courses=(Course.MAINS, Course.RICE_BREADS))
    assert carb_kind(Plate(biryani)) == "rice"


def test_the_same_fresh_side_not_two_days_in_a_row_and_at_most_twice() -> None:
    raita = side(9)
    monday = Plate(dish(1, ("mutton",)), side=raita)
    assert not fits(
        Plate(dish(2, ("paneer",)), side=raita), 1, slots(monday), request()
    )
    week = slots(monday, None, Plate(dish(2, ("paneer",)), side=raita))
    assert not fits(Plate(dish(3, ("tofu",)), side=raita), 5, week, request())


def test_a_cuisine_at_most_three_times_only_when_surprise_me() -> None:
    week = slots(
        Plate(dish(1, ("mutton",), cuisine=Cuisine.THAI)),
        None,
        Plate(dish(2, ("paneer",), cuisine=Cuisine.THAI)),
        None,
        Plate(dish(3, ("tofu",), cuisine=Cuisine.THAI)),
    )
    # Days 0, 2 and 4 are Thai already.
    fourth = Plate(dish(9, ("egg",), cuisine=Cuisine.THAI))
    assert not fits(fourth, 6, week, request())
    assert fits(fourth, 6, week, request(cuisines=frozenset({Cuisine.THAI})))


def test_a_long_wait_is_never_on_the_first_day() -> None:
    soaked = Plate(dish(1, ("toor-dal",), wait=8 * 60))
    assert not fits(soaked, 0, slots(), request())
    assert fits(soaked, 1, slots(), request())
    short = Plate(dish(2, ("toor-dal",), wait=60))
    assert fits(short, 0, slots(), request())


def test_two_long_waits_never_start_on_the_same_date() -> None:
    # Dinner at 19:00: a 20-hour soak starts at 23:00 two days before, the
    # same date as a 9-hour soak for the next day's dinner... both start on
    # the 8th here.
    first = Plate(dish(1, ("toor-dal",), wait=9 * 60))  # Wed dinner: Wed 10:00
    second = Plate(dish(2, ("mutton",), wait=20 * 60))  # Thu dinner: Wed 23:00
    week = slots(None, None, first)
    assert not fits(second, 3, week, request())
    assert fits(second, 4, week, request())


def test_a_wait_starts_at_dinner_time_minus_the_wait_in_local_time() -> None:
    plate = Plate(dish(1, wait=12 * 60), side=side(2, wait=60))
    start = wait_start(plate, date(2026, 12, 9), time(20, 30))
    assert start is not None
    assert start.starts_at == datetime(2026, 12, 9, 8, 30)
    assert start.wait_minutes == 12 * 60
    assert start.note == "soak overnight"


def test_the_longest_wait_of_any_part_is_the_plates_wait() -> None:
    plate = Plate(dish(1), carb=carb(2, wait=10 * 60))
    start = wait_start(plate, date(2026, 12, 9), time(19, 0))
    assert start is not None
    assert start.wait_minutes == 10 * 60


# ---------------------------------------------------------------- the week


PROTEINS = ("chicken-thigh", "paneer", "toor-dal", "mutton", "tofu", "egg", "prawns")
INDIAN = (
    Cuisine.NORTH_INDIAN,
    Cuisine.SOUTH_INDIAN,
    Cuisine.EAST_INDIAN,
    Cuisine.WEST_INDIAN,
)


def book(count: int = 14, **fields: object) -> list[Recipe]:
    """Mains with varied proteins, each with its own rice and raita."""
    recipes: list[Recipe] = []
    for n in range(count):
        main_id = 100 + n
        cuisine = INDIAN[n % len(INDIAN)]
        recipes.append(
            dish(
                main_id,
                (PROTEINS[n % len(PROTEINS)], "okra" if n % 2 else "spinach"),
                cuisine=cuisine,
                pairs=(200 + n, 300 + n),
                protein=10.0 + n * 2,
                **fields,  # type: ignore[arg-type]
            )
        )
        recipes.append(carb(200 + n, f"Bread {n}", cuisine=cuisine))
        recipes.append(side(300 + n, f"Side {n}", cuisine=cuisine))
    return recipes


def test_a_week_has_one_plate_a_day_that_keeps_every_rule() -> None:
    week = plan_week(book(), request())
    assert [day.date for day in week.days] == list(WEEK)
    plates: list[Plate | None] = [day.plate for day in week.days]
    for index, plate in enumerate(plates):
        assert plate is not None
        assert fits(plate, index, plates, request())


def test_a_day_no_plate_fits_relaxes_variety_rather_than_stay_empty() -> None:
    # Seven Thai mains, all chicken: "Surprise me" allows Thai three times
    # and chicken never on two days in a row.
    recipes = [dish(n, ("chicken-thigh",), cuisine=Cuisine.THAI) for n in range(7)]
    week = plan_week(recipes, request())
    assert len(week.days) == 7
    assert len({day.plate.main.id for day in week.days}) == 7


def test_a_relaxed_day_still_never_repeats_a_recipe() -> None:
    recipes = [dish(n, ("chicken-thigh",), cuisine=Cuisine.THAI) for n in range(3)]
    week = plan_week(recipes, request())
    assert len(week.days) == 3


def test_the_same_request_and_seed_give_the_same_week() -> None:
    recipes = book()
    first = plan_week(recipes, request(seed=7))
    again = plan_week(list(reversed(recipes)), request(seed=7))
    assert first == again


def test_another_seed_shuffles_the_week() -> None:
    recipes = book(30)
    weeks = {
        tuple(d.plate.main.id for d in plan_week(recipes, request(seed=s)).days)
        for s in range(1, 6)
    }
    assert len(weeks) > 1


def test_plates_below_the_target_are_not_used_while_others_meet_it() -> None:
    week = plan_week(book(20), request(min_plate_protein_g=30))
    assert all(day.plate.protein_g >= 30 for day in week.days)
    assert not any(day.short_of_target for day in week.days)


def test_when_nothing_meets_the_target_the_closest_plates_are_marked_short() -> None:
    week = plan_week(book(10), request(min_plate_protein_g=35))
    assert len(week.days) == 7
    shorts = [day for day in week.days if day.short_of_target]
    assert shorts
    assert all(day.plate.protein_g < 35 for day in shorts)
    best = sorted((d.plate.protein_g for d in week.days), reverse=True)
    assert best[0] == max(
        Plate(r, carb=carb(0), side=side(0)).protein_g
        for r in book(10)
        if Course.MAINS in r.tags.courses
    )


def test_once_the_plates_that_meet_the_target_run_out_the_closest_fill_in() -> None:
    proteins = ("chicken-thigh", "paneer", "toor-dal", "mutton", "tofu")
    recipes = [
        dish(
            n,
            (proteins[n],),
            cuisine=INDIAN[n % 4],
            protein=40.0 if n < 2 else 10.0 + n,
        )
        for n in range(5)
    ]
    week = plan_week(recipes, request(dates=WEEK[:5], min_plate_protein_g=30))
    assert len(week.days) == 5
    met = [d for d in week.days if not d.short_of_target]
    assert len(met) == 2
    assert all(d.plate.protein_g >= 30 for d in met)
    assert all(d.plate.protein_g < 30 for d in week.days if d.short_of_target)


def test_short_days_take_the_most_protein_whatever_the_score_or_seed() -> None:
    proteins = ("chicken-thigh", "paneer", "toor-dal", "mutton", "tofu")
    strong = [
        dish(n, (proteins[n % 5],), cuisine=INDIAN[n % 4], protein=25.0 + n)
        for n in range(3)
    ]
    weak = [
        dish(50 + n, (proteins[n % 5],), cuisine=INDIAN[n % 4], protein=5.0)
        for n in range(30)
    ]
    # The weak mains are saved and use what the pantry has, so they score higher.
    favoured = frozenset(r.id for r in weak)
    for seed in range(4):
        week = plan_week(
            strong + weak,
            request(
                dates=WEEK[:3],
                min_plate_protein_g=35,
                saved_recipe_ids=favoured,
                seed=seed,
            ),
        )
        assert sorted(d.plate.main.id.int for d in week.days) == [0, 1, 2]
        assert all(d.short_of_target for d in week.days)


def test_cuisines_limit_the_mains() -> None:
    recipes = book() + [
        dish(900 + n, (PROTEINS[n],), cuisine=Cuisine.ITALIAN, name=f"Pasta {n}")
        for n in range(7)
    ]
    week = plan_week(recipes, request(cuisines=frozenset({Cuisine.ITALIAN})))
    assert {day.plate.main.tags.cuisine for day in week.days} == {Cuisine.ITALIAN}


def test_a_kept_plate_stays_as_it_is() -> None:
    recipes = book()
    keep = {WEEK[2]: KeptPlate(main_id=UUID(int=105), side_ids=(UUID(int=205),))}
    week = plan_week(recipes, request(keep=keep))
    wednesday = week.days[2].plate
    assert wednesday.main.id == UUID(int=105)
    assert wednesday.carb is not None
    assert wednesday.carb.id == UUID(int=205)
    assert wednesday.side is None


def test_a_kept_plate_whose_main_is_gone_is_planned_again() -> None:
    keep = {WEEK[2]: KeptPlate(main_id=UUID(int=999))}
    week = plan_week(book(), request(keep=keep))
    assert len(week.days) == 7


def test_reuses_names_fresh_items_an_earlier_day_also_uses() -> None:
    week = plan_week(book(), request())
    seen: set[str] = set()
    for day in week.days:
        assert set(day.reuses) <= seen
        seen |= {i.id for part in day.plate.parts for i in part.ingredients}


@pytest.mark.parametrize("count", [0, MAX_DAYS + 1])
def test_a_week_is_one_to_seven_days(count: int) -> None:
    dates = tuple(MON + timedelta(days=n) for n in range(count))
    with pytest.raises(ValueError, match="1 to 7 days"):
        plan_week(book(), request(dates=dates))


def test_the_average_is_over_the_planned_days() -> None:
    week = plan_week(book(), request())
    expected = round(sum(d.plate.protein_g for d in week.days) / len(week.days), 1)
    assert week.average("protein_g") == expected


# ---------------------------------------------------------------- rule 2


def planned(recipes: Sequence[Recipe], req: PlanRequest) -> dict[date, Plate]:
    return {day.date: day.plate for day in plan_week(recipes, req).days}


def test_three_swaps_for_a_day_none_the_current_main() -> None:
    recipes = book(20)
    req = request()
    week = planned(recipes, req)
    found = alternatives(recipes, req, week, WEEK[3], SwapPart.PLATE)
    assert len(found) == ALTERNATIVES
    mains = [a.day.plate.main.id for a in found]
    assert week[WEEK[3]].main.id not in mains
    assert len(set(mains)) == len(mains)
    others = [p for d, p in week.items() if d != WEEK[3]]
    assert not any(a.day.plate.main.id in {p.main.id for p in others} for a in found)


def test_a_side_swap_keeps_the_main() -> None:
    main = dish(1, ("mutton",), pairs=(2, 3, 4, 5))
    recipes = [main, carb(2), carb(3, "Phulka"), side(4), side(5, "Kachumber")]
    req = request(dates=(MON,))
    week = {MON: Plate(main, carb=recipes[1], side=recipes[3])}
    found = alternatives(recipes, req, week, MON, SwapPart.SIDE)
    assert found
    assert all(a.day.plate.main.id == main.id for a in found)
    assert week[MON] not in [a.day.plate for a in found]


def test_a_swap_says_why_in_order_reuses_in_kitchen_buy() -> None:
    okra_main = dish(1, ("okra", "salt"), cuisine=Cuisine.FRENCH)
    spinach_main = dish(2, ("spinach",), cuisine=Cuisine.FRENCH)
    potato_main = dish(3, ("potato",), cuisine=Cuisine.FRENCH)
    other = dish(4, ("okra", "mutton"), cuisine=Cuisine.FRENCH)
    recipes = [okra_main, spinach_main, potato_main, other]
    req = request(dates=WEEK[:2], have=("potato",))
    week = {WEEK[0]: Plate(other)}
    found = {
        a.day.plate.main.id: a.reason
        for a in alternatives(recipes, req, week, WEEK[1], SwapPart.PLATE)
    }
    assert found[okra_main.id].kind is ReasonKind.REUSES
    assert found[okra_main.id].ingredient_ids == ("okra",)
    assert found[potato_main.id].kind is ReasonKind.IN_KITCHEN
    assert found[spinach_main.id].kind is ReasonKind.BUY
    assert found[spinach_main.id].ingredient_ids == ("spinach",)


def test_a_swap_for_a_day_outside_the_plan_is_refused() -> None:
    with pytest.raises(ValueError, match="not in the plan"):
        alternatives(book(), request(), {}, date(2027, 1, 1), SwapPart.PLATE)
