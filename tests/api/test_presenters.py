from dataclasses import replace
from uuid import UUID

from recipe_app.api.photos import PhotoLinks
from recipe_app.api.presenters import (
    _scored_card,
    found_recipes,
    recipe_detail,
    recipe_summaries,
)
from recipe_app.domain.catalog import parse_catalog
from recipe_app.domain.content import Amount, RecipeContent, RecipeWithContent
from recipe_app.domain.image import Image
from recipe_app.domain.matching import ScoredMatch
from recipe_app.domain.nutrition_facts import Badge, NutritionFacts
from recipe_app.domain.recipe import Recipe, build_recipe
from recipe_app.domain.recipe_search import Found
from recipe_app.domain.units import Unit
from tests.domain.factories import catalog, category, ingredient

PHOTOS = PhotoLinks()
FOLDER = f"https://images.stovekin.app/dishes/{UUID(int=3)}/0123456789ab"
CATALOG = parse_catalog(catalog(category(), ingredient()))
RECIPE = build_recipe(
    id=UUID(int=3),
    name="Boiled potatoes",
    prep_minutes=5,
    cook_minutes=20,
    ingredient_ids=["potato"],
    catalog=CATALOG,
)


def test_photo_url_is_versioned() -> None:
    """ADR-0008 rule 6, ADR-0021 rule 2: a regenerated photo is a new URL, so
    caches can keep it."""
    content = RecipeContent(
        serves=2,
        amounts=(Amount(value=4, unit=Unit.MEDIUM),),
        steps=("Boil the potatoes.", "Serve."),
        image=Image(version="0123456789ab", sizes=(400, 800), alt="x"),
    )

    detail = recipe_detail(RecipeWithContent(recipe=RECIPE, content=content), PHOTOS)

    assert detail.image is not None
    assert detail.image.url == f"{FOLDER}/800.webp"
    assert detail.serves == 2
    assert (detail.ingredients[0].amount, detail.ingredients[0].unit) == (
        4,
        Unit.MEDIUM,
    )


def test_the_card_carries_the_photo_with_the_same_versioned_url() -> None:
    """ADR-0010: the swipe card shows the photo, so the card has its URL."""
    photo = Image(version="0123456789ab", sizes=(400, 800), alt="x")
    match = ScoredMatch(
        recipe=replace(RECIPE, image=photo),
        score_int=1,
        match_tenths=1000,
        matched=RECIPE.ingredients,
        missing=(),
        assumed=(),
    )
    plain = ScoredMatch(
        recipe=RECIPE,
        score_int=1,
        match_tenths=1000,
        matched=RECIPE.ingredients,
        missing=(),
        assumed=(),
    )

    card, bare = _scored_card(match, PHOTOS), _scored_card(plain, PHOTOS)

    assert card.image is not None
    assert card.image.url == f"{FOLDER}/800.webp"
    assert card.image.alt == "x"
    assert bare.image is None


def test_a_local_stand_in_replaces_the_host() -> None:
    """ADR-0021 rule 11: tests point RECIPE_APP_MEDIA_URL away from the host."""
    photos = PhotoLinks("http://127.0.0.1:9")
    photo = Image(version="0123456789ab", sizes=(400, 800), alt="x")

    image = photos.image(RECIPE.id, photo)

    assert image is not None
    assert image.url == f"http://127.0.0.1:9/dishes/{RECIPE.id}/0123456789ab/800.webp"


def test_on_the_photo_host_every_size_has_a_full_url() -> None:
    """ADR-0021 rules 2 and 5: <host>/dishes/<id>/<version>/<width>.webp,
    smallest first, and url is always the 800 px one."""
    photo = Image(version="0123456789ab", sizes=(400, 800, 1200), alt="x")

    image = PHOTOS.image(RECIPE.id, photo)

    assert image is not None
    assert image.url == f"{FOLDER}/800.webp"
    assert [(s.width, s.url) for s in image.sizes] == [
        (400, f"{FOLDER}/400.webp"),
        (800, f"{FOLDER}/800.webp"),
        (1200, f"{FOLDER}/1200.webp"),
    ]
    assert image.alt == "x"


def test_a_card_and_its_recipe_screen_get_the_same_photo_urls() -> None:
    photos = PhotoLinks("https://images.stovekin.app")
    photo = Image(version="0123456789ab", sizes=(400, 800), alt="x")
    recipe = replace(RECIPE, image=photo)
    match = ScoredMatch(
        recipe=recipe,
        score_int=1,
        match_tenths=1000,
        matched=RECIPE.ingredients,
        missing=(),
        assumed=(),
    )
    content = RecipeContent(
        serves=2,
        amounts=(Amount(value=4, unit=Unit.MEDIUM),),
        steps=("Boil the potatoes.", "Serve."),
        image=photo,
    )

    card = _scored_card(match, photos)
    detail = recipe_detail(RecipeWithContent(recipe=recipe, content=content), photos)
    (pair,) = recipe_summaries([recipe], photos).results

    assert card.image == detail.image == pair.image


FACTS = NutritionFacts(
    kcal=385,
    protein_g=24.0,
    carbs_g=40.0,
    fat_g=12.0,
    fibre_g=8.0,
    sugar_g=6.5,
    badges=(Badge.HIGH_PROTEIN, Badge.HIGH_FIBRE),
)


def _scored(recipe: Recipe) -> ScoredMatch:
    return ScoredMatch(
        recipe=recipe,
        score_int=1,
        match_tenths=1000,
        matched=RECIPE.ingredients,
        missing=(),
        assumed=(),
    )


def test_the_detail_carries_every_nutrient_and_the_badges() -> None:
    """ADR-0020 rule 7: the recipe screen's panel."""
    fed = replace(RECIPE, nutrition=FACTS)

    detail = recipe_detail(RecipeWithContent(recipe=fed, content=None), PHOTOS)
    bare = recipe_detail(RecipeWithContent(recipe=RECIPE, content=None), PHOTOS)

    assert detail.nutrition is not None
    assert detail.nutrition.model_dump() == {
        "kcal": 385,
        "protein_g": 24.0,
        "carbs_g": 40.0,
        "fat_g": 12.0,
        "fibre_g": 8.0,
        "sugar_g": 6.5,
        "badges": [Badge.HIGH_PROTEIN, Badge.HIGH_FIBRE],
    }
    assert bare.nutrition is None


def test_cards_carry_only_the_summary_line_and_badges() -> None:
    """ADR-0020 rule 7: swipe and search cards get kcal, protein, fibre, badges."""
    fed = replace(RECIPE, nutrition=FACTS)
    expected = {
        "kcal": 385,
        "protein_g": 24.0,
        "fibre_g": 8.0,
        "badges": [Badge.HIGH_PROTEIN, Badge.HIGH_FIBRE],
    }

    card = _scored_card(_scored(fed), PHOTOS)
    (found,) = found_recipes(Found(recipes=(fed,), total=1), PHOTOS).results

    assert card.nutrition is not None
    assert card.nutrition.model_dump() == expected
    assert found.nutrition is not None
    assert found.nutrition.model_dump() == expected
    assert _scored_card(_scored(RECIPE), PHOTOS).nutrition is None


def test_a_recipe_without_content_still_lists_its_ingredients() -> None:
    detail = recipe_detail(RecipeWithContent(recipe=RECIPE, content=None), PHOTOS)

    assert detail.serves is None
    assert detail.steps == []
    assert detail.image is None
    assert [(i.id, i.amount, i.unit) for i in detail.ingredients] == [
        ("potato", None, None)
    ]


def test_the_plan_ahead_wait_is_on_the_detail() -> None:
    waits = build_recipe(
        id=UUID(int=4),
        name="Soaked potatoes",
        prep_minutes=5,
        cook_minutes=20,
        ingredient_ids=["potato"],
        catalog=CATALOG,
        plan_ahead={"wait_minutes": 480, "note": "soak overnight"},
    )

    detail = recipe_detail(RecipeWithContent(recipe=waits, content=None), PHOTOS)
    plain = recipe_detail(RecipeWithContent(recipe=RECIPE, content=None), PHOTOS)

    assert detail.plan_ahead is not None
    assert (detail.plan_ahead.wait_minutes, detail.plan_ahead.note) == (
        480,
        "soak overnight",
    )
    assert plain.plan_ahead is None


def test_the_plan_ahead_wait_is_on_the_summary_and_pairing() -> None:
    waits = build_recipe(
        id=UUID(int=4),
        name="Soaked potatoes",
        prep_minutes=5,
        cook_minutes=20,
        ingredient_ids=["potato"],
        catalog=CATALOG,
        plan_ahead={"wait_minutes": 480, "note": "soak overnight"},
    )

    soaked, plain = recipe_summaries([waits, RECIPE], PHOTOS).results

    assert soaked.plan_ahead is not None
    assert (soaked.plan_ahead.wait_minutes, soaked.plan_ahead.note) == (
        480,
        "soak overnight",
    )
    assert plain.plan_ahead is None


TAGGED_CATALOG = parse_catalog(
    catalog(
        category(),
        ingredient(),
        ingredient(id="paneer", name="Paneer", diet="vegetarian", allergens=["dairy"]),
        ingredient(
            id="naan", name="Naan", diet="vegetarian", allergens=["gluten", "dairy"]
        ),
    )
)


def test_the_detail_names_which_ingredients_bring_each_allergen() -> None:
    """ADR-0012: the allergy note says what in the recipe is the problem."""
    side = build_recipe(
        id=UUID(int=6),
        name="Naan",
        prep_minutes=10,
        cook_minutes=10,
        ingredient_ids=["naan"],
        catalog=TAGGED_CATALOG,
        tags={"courses": ["rice-breads"], "moods": ["comforting"]},
    )
    main = build_recipe(
        id=UUID(int=5),
        name="Paneer with naan",
        prep_minutes=10,
        cook_minutes=20,
        ingredient_ids=["paneer", "naan", "potato"],
        catalog=TAGGED_CATALOG,
        tags={
            "cuisine": "north-indian",
            "courses": ["mains"],
            "moods": ["creamy", "comforting"],
            "pairs_with": [str(side.id)],
        },
    )

    detail = recipe_detail(
        RecipeWithContent(recipe=main, content=None, pairs=(side,)), PHOTOS
    )

    assert [
        (a.allergen.value, [i.id for i in a.ingredients]) for a in detail.allergens
    ] == [("dairy", ["paneer", "naan"]), ("gluten", ["naan"])]
    assert detail.cuisine is not None
    assert detail.cuisine.value == "north-indian"
    assert [c.value for c in detail.courses] == ["mains"]
    assert [m.value for m in detail.moods] == ["creamy", "comforting"]
    assert detail.jain is True
    assert [(p.id, p.name) for p in detail.pairs_with] == [(side.id, "Naan")]
    assert [a.value for a in detail.pairs_with[0].allergens] == ["dairy", "gluten"]
    assert detail.pairs_with[0].ingredient_ids == [item.id for item in side.ingredients]


def test_the_card_carries_tags_and_allergens() -> None:
    recipe = build_recipe(
        id=UUID(int=7),
        name="Paneer potatoes",
        prep_minutes=5,
        cook_minutes=20,
        ingredient_ids=["paneer", "potato"],
        catalog=TAGGED_CATALOG,
        tags={"courses": ["sides"], "moods": ["hearty"]},
    )
    match = ScoredMatch(
        recipe=recipe,
        score_int=1,
        match_tenths=1000,
        matched=recipe.ingredients,
        missing=(),
        assumed=(),
    )

    card = _scored_card(match, PHOTOS)

    assert card.cuisine is None
    assert [c.value for c in card.courses] == ["sides"]
    assert [m.value for m in card.moods] == ["hearty"]
    assert [a.value for a in card.allergens] == ["dairy"]
    assert card.jain is True
    assert card.weather_fit is False
    assert _scored_card(replace(match, weather_fit=True), PHOTOS).weather_fit is True


def test_an_ingredient_photo_lives_under_ingredients() -> None:
    photos = PhotoLinks("https://images.stovekin.app")
    photo = Image(version="0123456789ab", sizes=(400, 800), alt="Paneer")

    image = photos.ingredient_image("paneer", photo)

    assert image is not None
    folder = "https://images.stovekin.app/ingredients/paneer/0123456789ab"
    assert image.url == f"{folder}/800.webp"
    assert [s.url for s in image.sizes] == [f"{folder}/400.webp", f"{folder}/800.webp"]
    assert photos.ingredient_image("paneer", None) is None
