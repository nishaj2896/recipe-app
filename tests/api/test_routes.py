from dataclasses import replace
from types import MappingProxyType

import pytest
from httpx import AsyncClient

from recipe_app.api.problems import NOT_READY, PROBLEM_MEDIA_TYPE
from recipe_app.api.readiness import begin_draining, stop_draining
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.food_rules import (
    LIGHTER_CARBS_BELOW_G,
    NOT_HALAL_IDS,
    ONION_GARLIC_IDS,
)
from recipe_app.domain.image import Image
from tests.apps import AppFactory, client_for

pytestmark = pytest.mark.anyio

SEARCH = "/api/v1/recipes/search"
FIND = "/api/v1/recipes"
CARDS = "/api/v1/recipes/cards"


async def test_search_card_shape(client: AsyncClient) -> None:
    response = await client.post(SEARCH, json={"ingredient_ids": ["potato", "peas"]})

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"results", "next_cursor", "ignored_ingredients"}
    first = body["results"][0]
    assert first["name"] == "Aloo Matar"
    assert first["tier"] == "scored"
    assert first["match_percentage"] == 100.0
    assert first["matched_ingredients"] == [
        {"id": "potato", "name": "Potato"},
        {"id": "peas", "name": "Peas"},
    ]
    assert first["missing_ingredients"] == []
    assert first["total_minutes"] == first["prep_minutes"] + first["cook_minutes"]
    assert first["diet"] == "vegetarian"
    assert first["plan_ahead"] is None
    assert first["image"] is None or set(first["image"]) == {"url", "alt", "sizes"}


async def test_mood_picks_lead_the_deck_and_mark_the_weather(
    client: AsyncClient,
) -> None:
    response = await client.post(
        SEARCH,
        json={
            "ingredient_ids": ["potato", "paneer", "chicken", "rice"],
            "courses": ["mains"],
            "moods": ["spicy", "tangy"],
            "weather": ["rainy-day-cosy"],
        },
    )

    assert response.status_code == 200
    cards = response.json()["results"]
    assert cards
    assert all("mains" in card["courses"] for card in cards)
    assert all({"spicy", "tangy"} & set(card["moods"]) for card in cards)
    assert any(card["weather_fit"] for card in cards)


async def test_food_rules_leave_out_what_they_rule_out(client: AsyncClient) -> None:
    response = await client.post(
        SEARCH,
        json={
            "ingredient_ids": ["potato", "paneer", "peas"],
            "diet": "vegetarian",
            "jain": True,
            "avoid_allergens": ["dairy"],
        },
    )

    cards = response.json()["results"]
    assert cards
    assert all(card["jain"] for card in cards)
    assert all("dairy" not in card["allergens"] for card in cards)


async def test_jain_without_a_vegetarian_diet_is_a_422(client: AsyncClient) -> None:
    response = await client.post(
        SEARCH, json={"ingredient_ids": ["potato"], "jain": True}
    )

    assert response.status_code == 422
    assert response.json()["errors"] == [
        {"field": "jain", "message": "needs diet vegetarian or vegan"}
    ]


async def test_an_unknown_ingredient_to_avoid_is_a_422(client: AsyncClient) -> None:
    response = await client.post(
        SEARCH,
        json={"ingredient_ids": ["potato"], "avoid_ingredient_ids": ["unicorn"]},
    )

    assert response.status_code == 422
    assert response.json()["errors"] == [
        {
            "field": "avoid_ingredient_ids",
            "message": "unknown ingredient 'unicorn'",
        }
    ]


async def test_recipe_search_shape_and_caching(client: AsyncClient) -> None:
    response = await client.get(FIND, params={"q": "aloo"})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=300"
    body = response.json()
    assert set(body) == {"results", "total", "fit_total"}
    assert body["total"] >= len(body["results"]) > 0
    # No food rules sent: every match fits (ADR-0012 rule 17).
    assert body["fit_total"] == body["total"]
    first = body["results"][0]
    assert set(first) == {
        "id",
        "name",
        "cuisine",
        "total_minutes",
        "diet",
        "jain",
        "image",
        "allergens",
        "ingredient_ids",
        "gluten_free_oats",
        "nutrition",
        "fits",
    }
    assert first["fits"] is True
    assert first["name"].lower().startswith("aloo")
    assert "potato" in first["ingredient_ids"]
    # ADR-0020 rule 7: a search card has only what its summary line needs.
    assert set(first["nutrition"]) == {"kcal", "protein_g", "fibre_g", "badges"}


async def test_recipe_search_ignores_food_rules_and_shows_allergens(
    client: AsyncClient,
) -> None:
    """ADR-0012 rule 4: every recipe can be found; the app marks the rest."""
    body = (await client.get(FIND, params={"q": "chicken", "limit": 20})).json()

    assert any(card["diet"] == "non_veg" for card in body["results"])
    assert all(isinstance(card["allergens"], list) for card in body["results"])


async def test_recipe_search_puts_recipes_that_keep_the_food_rules_first(
    client: AsyncClient,
) -> None:
    """ADR-0012 rule 17: nothing is hidden; the ones that fit come first."""
    plain = (await client.get(FIND, params={"q": "noodles", "limit": 20})).json()
    vegan = (
        await client.get(FIND, params={"q": "noodles", "limit": 20, "diet": "vegan"})
    ).json()

    assert vegan["total"] == plain["total"]
    assert 0 < vegan["fit_total"] < vegan["total"]
    fits = [card["fits"] for card in vegan["results"]]
    assert fits == sorted(fits, reverse=True)
    assert all(card["fits"] == (card["diet"] == "vegan") for card in vegan["results"])


async def test_recipe_search_takes_every_food_rule_as_a_query_parameter(
    client: AsyncClient,
) -> None:
    response = await client.get(
        FIND,
        params=[
            ("q", "groundnut"),
            ("diet", "vegetarian"),
            ("jain", "true"),
            ("avoid_allergens", "peanuts"),
            ("avoid_allergens", "gluten"),
            ("avoid_ingredient_ids", "paneer"),
            ("no_onion_garlic", "true"),
            ("halal", "true"),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] > 0
    for card in body["results"]:
        if card["fits"]:
            assert "peanuts" not in card["allergens"]
            assert card["jain"]


async def test_recipe_search_jain_needs_a_vegetarian_diet(client: AsyncClient) -> None:
    response = await client.get(FIND, params={"q": "dal", "jain": "true"})

    assert response.status_code == 422


async def test_recipe_search_pages_with_offset(client: AsyncClient) -> None:
    first = (await client.get(FIND, params={"q": "pa", "limit": 5})).json()
    second = (
        await client.get(FIND, params={"q": "pa", "limit": 5, "offset": 5})
    ).json()

    assert first["total"] == second["total"] > 10
    shown = [card["id"] for card in first["results"] + second["results"]]
    assert len(set(shown)) == 10


@pytest.mark.parametrize(
    ("params", "field"),
    [
        pytest.param({"q": "a"}, "q", id="one-letter"),
        pytest.param({"q": "a" * 61}, "q", id="too-long"),
        pytest.param({}, "q", id="missing"),
        pytest.param({"q": "pa", "limit": 21}, "limit", id="limit-too-big"),
        pytest.param({"q": "pa", "limit": 0}, "limit", id="limit-zero"),
        pytest.param({"q": "pa", "offset": 201}, "offset", id="offset-too-big"),
    ],
)
async def test_recipe_search_rejects_bad_parameters(
    client: AsyncClient, params: dict[str, str | int], field: str
) -> None:
    response = await client.get(FIND, params=params)

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert [error["field"] for error in response.json()["errors"]] == [field]


async def test_all_staples_card_has_no_percentage(client: AsyncClient) -> None:
    response = await client.post(SEARCH, json={"ingredient_ids": ["kingfish"]})

    staples = [c for c in response.json()["results"] if c["tier"] == "all_staples"]
    assert staples
    assert all(card["match_percentage"] is None for card in staples)
    assert all(card["matched_ingredients"] == [] for card in staples)
    assert all(card["missing_ingredients"] == [] for card in staples)


async def test_ignored_ingredients_are_listed(client: AsyncClient) -> None:
    response = await client.post(
        SEARCH, json={"ingredient_ids": ["potato", "salt"], "excluded_staples": []}
    )

    assert response.json()["ignored_ingredients"] == [
        {"id": "salt", "name": "Salt", "reason": "now_staple"}
    ]


async def test_recipe_detail(client: AsyncClient) -> None:
    card = (await client.post(SEARCH, json={"ingredient_ids": ["potato"]})).json()[
        "results"
    ][0]

    response = await client.get(f"/api/v1/recipes/{card['id']}")

    assert response.status_code == 200
    detail = response.json()
    assert detail["id"] == card["id"]
    assert detail["name"] == card["name"]
    potato = next(item for item in detail["ingredients"] if item["id"] == "potato")
    assert potato["name"] == "Potato"
    assert potato["unit"] is not None
    assert potato["amount"] > 0
    assert 1 <= detail["serves"] <= 12
    assert len(detail["steps"]) >= 2
    assert detail["image"] is None or set(detail["image"]) == {"url", "alt", "sizes"}
    # ADR-0020 rule 7: the whole panel on the detail, the line on the card.
    nutrition = detail["nutrition"]
    assert set(nutrition) == {
        "kcal",
        "protein_g",
        "carbs_g",
        "fat_g",
        "fibre_g",
        "sugar_g",
        "badges",
    }
    assert nutrition["kcal"] > 0
    assert card["nutrition"] == {
        key: nutrition[key] for key in ("kcal", "protein_g", "fibre_g", "badges")
    }


async def test_recipe_detail_marks_to_taste_ingredients(client: AsyncClient) -> None:
    jeera_aloo = "01a15175-3c01-7f7f-bbc8-f5c5fce48a60"

    detail = (await client.get(f"/api/v1/recipes/{jeera_aloo}")).json()

    salt = next(item for item in detail["ingredients"] if item["id"] == "salt")
    assert (salt["amount"], salt["unit"]) == (None, None)


async def test_recipe_cards_in_the_order_asked(client: AsyncClient) -> None:
    cards = (
        await client.post(SEARCH, json={"ingredient_ids": ["potato", "paneer"]})
    ).json()["results"][:3]
    ids = [card["id"] for card in reversed(cards)]
    unknown = "01938e5c-0000-7000-8000-000000000000"

    response = await client.get(CARDS, params={"ids": [ids[0], unknown, *ids[1:]]})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=300"
    results = response.json()["results"]
    assert [r["id"] for r in results] == ids
    assert set(results[0]) == {
        "id",
        "name",
        "total_minutes",
        "courses",
        "diet",
        "jain",
        "allergens",
        "ingredient_ids",
        "gluten_free_oats",
        "image",
        "plan_ahead",
    }
    assert results[0]["name"] == cards[-1]["name"]


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"ids": "not-a-uuid"},
        {"ids": [f"01938e5c-0000-7000-8000-{n:012d}" for n in range(51)]},
    ],
)
async def test_recipe_cards_rejects_bad_ids(
    client: AsyncClient, params: dict[str, str | list[str]]
) -> None:
    response = await client.get(CARDS, params=params)

    assert response.status_code == 422


@pytest.mark.parametrize("path", ["/api/v1/ingredients", "/api/v1/staples"])
async def test_catalog_lists_send_an_etag_and_honour_if_none_match(
    client: AsyncClient, path: str
) -> None:
    first = await client.get(path)
    etag = first.headers["etag"]

    again = await client.get(path, headers={"If-None-Match": etag})
    weak = await client.get(path, headers={"If-None-Match": f'"other", W/{etag}'})
    star = await client.get(path, headers={"If-None-Match": "*"})
    stale = await client.get(path, headers={"If-None-Match": '"sha256-old"'})

    assert first.status_code == 200
    assert first.headers["cache-control"] == "public, no-cache"
    assert etag.startswith('"sha256-')
    assert (again.status_code, again.content) == (304, b"")
    assert again.headers["etag"] == etag
    assert weak.status_code == star.status_code == 304
    assert stale.status_code == 200
    assert stale.content == first.content


async def test_etag_is_the_same_on_every_pod(make_app: AppFactory) -> None:
    """Two apps built from the same files must agree, or 304s never happen."""
    async with client_for(make_app()) as one, client_for(make_app()) as two:
        a = await one.get("/api/v1/ingredients")
        b = await two.get("/api/v1/ingredients")

    assert a.headers["etag"] == b.headers["etag"]
    assert a.content == b.content


async def test_ingredient_entry_shape(client: AsyncClient) -> None:
    body = (await client.get("/api/v1/ingredients")).json()
    potato = next(i for i in body["ingredients"] if i["id"] == "potato")

    assert potato == {
        "id": "potato",
        "name": "Potato",
        "class": "A",
        "kind": None,
        "category": {"id": "vegetables", "name": potato["category"]["name"]},
        "diet": "vegan",
        "search_terms": potato["search_terms"],
        "image": potato["image"],
    }


async def test_an_ingredient_with_a_photo_lists_its_urls(
    make_app: AppFactory, real_catalog: IngredientCatalog
) -> None:
    photo = Image(version="0123456789ab", sizes=(400, 800), alt="Paneer")
    paneer = replace(real_catalog.by_id["paneer"], image=photo)
    catalog = replace(
        real_catalog, by_id=MappingProxyType({**real_catalog.by_id, "paneer": paneer})
    )

    async with client_for(make_app(catalog=catalog)) as client:
        body = (await client.get("/api/v1/ingredients")).json()

    image = next(i for i in body["ingredients"] if i["id"] == "paneer")["image"]
    folder = "/ingredients/paneer/0123456789ab"
    assert image["alt"] == "Paneer"
    assert image["url"].endswith(f"{folder}/800.webp")
    assert [
        (s["width"], s["url"].endswith(f"{folder}/{s['width']}.webp"))
        for s in image["sizes"]
    ] == [
        (400, True),
        (800, True),
    ]


async def test_healthz(client: AsyncClient) -> None:
    response = await client.get("/healthz")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


async def test_readyz_is_ready_until_the_process_drains(client: AsyncClient) -> None:
    ready = await client.get("/readyz")
    begin_draining()
    try:
        draining = await client.get("/readyz")
        served = await client.get("/api/v1/ingredients")
    finally:
        stop_draining()

    assert (ready.status_code, ready.json()) == (200, {"status": "ready"})
    assert draining.status_code == 503
    assert draining.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert "retry-after" not in draining.headers
    body = draining.json()
    assert body["type"] == NOT_READY
    assert body["request_id"] == draining.headers["x-request-id"]
    # Draining stops new traffic arriving; it never refuses what does arrive.
    assert served.status_code == 200


async def test_unknown_route_is_a_problem(client: AsyncClient) -> None:
    response = await client.get("/api/v1/nope")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
    }


async def test_wrong_method_is_a_problem_with_allow(client: AsyncClient) -> None:
    response = await client.post("/api/v1/staples")

    assert response.status_code == 405
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert response.headers["allow"] == "GET"


@pytest.mark.parametrize("method", ["GET", "PUT", "PATCH", "DELETE"])
async def test_wrong_method_on_search_is_405_not_a_recipe_id(
    client: AsyncClient, method: str
) -> None:
    response = await client.request(method, SEARCH)

    assert response.status_code == 405
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert response.headers["allow"] == "POST"


async def test_trailing_slash_is_not_redirected(client: AsyncClient) -> None:
    card = (await client.post(SEARCH, json={"ingredient_ids": ["potato"]})).json()[
        "results"
    ][0]

    response = await client.get(f"/api/v1/recipes/{card['id']}/")

    assert response.status_code == 404
    assert "location" not in response.headers


async def test_badge_filters_deal_only_recipes_with_the_badge(
    client: AsyncClient,
) -> None:
    """ADR-0020 rule 7: the High protein and High fibre food rules."""
    pantry = ["chicken", "egg", "paneer", "chickpeas", "kidney-beans", "rice", "potato"]
    for flag, badge in (("high_protein", "high-protein"), ("high_fibre", "high-fibre")):
        response = await client.post(
            SEARCH, json={"ingredient_ids": pantry, flag: True}
        )

        assert response.status_code == 200
        cards = response.json()["results"]
        assert cards
        assert all(badge in card["nutrition"]["badges"] for card in cards)


async def test_on_off_food_rules_deal_only_recipes_that_keep_them(
    client: AsyncClient,
) -> None:
    """ADR-0012 rule 15 and ADR-0020 rule 9: No onion, garlic, Lighter on
    carbs and Iron-rich."""
    pantry = [
        "chicken",
        "egg",
        "paneer",
        "chickpeas",
        "spinach",
        "toor-dal",
        "rice",
        "potato",
    ]

    no_alliums = await client.post(
        SEARCH, json={"ingredient_ids": pantry, "limit": 20, "no_onion_garlic": True}
    )
    lighter = await client.post(
        SEARCH, json={"ingredient_ids": pantry, "lighter_carbs": True, "limit": 5}
    )
    iron = await client.post(
        SEARCH, json={"ingredient_ids": pantry, "iron_rich": True, "limit": 20}
    )

    assert {r.status_code for r in (no_alliums, lighter, iron)} == {200}
    allium_cards = no_alliums.json()["results"]
    assert allium_cards
    for card in allium_cards:
        listed = (
            card["matched_ingredients"]
            + card["missing_ingredients"]
            + card["assumed_staples"]
        )
        assert not {item["id"] for item in listed} & ONION_GARLIC_IDS
    assert lighter.json()["results"]
    for card in lighter.json()["results"]:
        detail = await client.get(f"/api/v1/recipes/{card['id']}")
        assert detail.json()["nutrition"]["carbs_g"] < LIGHTER_CARBS_BELOW_G
    assert iron.json()["results"]


async def test_halal_deals_no_pork_gelatin_or_alcohol(client: AsyncClient) -> None:
    """ADR-0012 rule 16."""
    pantry = ["pork", "bacon", "sausages", "white-wine", "mirin", "rice", "chicken"]

    off = await client.post(SEARCH, json={"ingredient_ids": pantry, "limit": 20})
    on = await client.post(
        SEARCH, json={"ingredient_ids": pantry, "limit": 20, "halal": True}
    )

    def ids(card: dict[str, list[dict[str, str]]]) -> set[str]:
        listed = (
            card["matched_ingredients"]
            + card["missing_ingredients"]
            + card["assumed_staples"]
        )
        return {item["id"] for item in listed}

    assert {off.status_code, on.status_code} == {200}
    assert any(ids(card) & NOT_HALAL_IDS for card in off.json()["results"])
    assert on.json()["results"]
    for card in on.json()["results"]:
        assert not ids(card) & NOT_HALAL_IDS


@pytest.mark.parametrize(
    "flag", ["no_onion_garlic", "lighter_carbs", "iron_rich", "halal"]
)
async def test_on_off_food_rules_are_strict_booleans(
    client: AsyncClient, flag: str
) -> None:
    response = await client.post(SEARCH, json={"ingredient_ids": ["rice"], flag: "yes"})

    assert response.status_code == 422
