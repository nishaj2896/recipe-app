"""ADR-0023: POST /plans/week and /plans/alternatives over the real book."""

from typing import Any

import pytest
from httpx import AsyncClient

from recipe_app.api.schemas import PlanWeekRequest
from recipe_app.domain.planner import PHULKA_ID, PROTEIN_STEPS, STEAMED_RICE_ID

pytestmark = pytest.mark.anyio

WEEK = "/api/v1/plans/week"
SWAPS = "/api/v1/plans/alternatives"
DAYS = [f"2026-12-{day:02d}" for day in range(7, 14)]


def kept(plates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "date": p["date"],
            "main_id": p["main"]["id"],
            "side_ids": [s["id"] for s in p["sides"]],
        }
        for p in plates
    ]


async def test_a_week_has_a_full_plate_for_every_day(client: AsyncClient) -> None:
    response = await client.post(WEEK, json={"days": DAYS})

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"days", "average"}
    assert [p["date"] for p in body["days"]] == DAYS
    first = body["days"][0]
    assert set(first) == {
        "date",
        "kind",
        "main",
        "main_protein",
        "sides",
        "nutrition",
        "total_minutes",
        "short_of_target",
        "plan_ahead",
        "reuses",
    }
    assert "mains" in first["main"]["courses"]
    assert set(first["nutrition"]) == {
        "kcal",
        "protein_g",
        "carbs_g",
        "fat_g",
        "fibre_g",
    }
    mains = [p["main"]["id"] for p in body["days"]]
    assert len(set(mains)) == len(mains)
    for plate in body["days"]:
        if plate["kind"] == "complete":
            assert not any("rice-breads" in s["courses"] for s in plate["sides"])


async def test_the_same_seed_gives_the_same_week_and_another_shuffles(
    client: AsyncClient,
) -> None:
    async def mains(seed: int) -> list[str]:
        response = await client.post(WEEK, json={"days": DAYS, "seed": seed})
        return [p["main"]["id"] for p in response.json()["days"]]

    assert await mains(4) == await mains(4)
    assert len({tuple(await mains(seed)) for seed in range(1, 5)}) > 1


async def test_food_rules_hold_for_every_part(client: AsyncClient) -> None:
    response = await client.post(
        WEEK,
        json={
            "days": DAYS,
            "diet": "vegetarian",
            "avoid_allergens": ["peanuts", "gluten"],
            "no_onion_garlic": True,
        },
    )

    assert response.status_code == 200
    for plate in response.json()["days"]:
        for part in [plate["main"], *plate["sides"]]:
            assert part["diet"] in {"vegan", "vegetarian"}
            assert not {"peanuts", "gluten"} & set(part["allergens"])
            assert not {"onion", "garlic"} & set(part["ingredient_ids"])


async def test_a_protein_target_is_met_or_marked_short(client: AsyncClient) -> None:
    response = await client.post(
        WEEK, json={"days": DAYS, "diet": "vegetarian", "min_plate_protein_g": 30}
    )

    assert response.status_code == 200
    for plate in response.json()["days"]:
        met = plate["nutrition"]["protein_g"] >= 30
        assert plate["short_of_target"] is not met


async def test_chosen_cuisines_limit_the_mains(client: AsyncClient) -> None:
    response = await client.post(WEEK, json={"days": DAYS, "cuisines": ["italian"]})

    assert response.status_code == 200
    ids = {p["main"]["id"] for p in response.json()["days"]}
    for main_id in ids:
        detail = (await client.get(f"/api/v1/recipes/{main_id}")).json()
        assert detail["cuisine"] == "italian"


async def test_a_kept_plate_comes_back_as_it_is(client: AsyncClient) -> None:
    first = (await client.post(WEEK, json={"days": DAYS})).json()["days"]
    keep = kept(first)[3:4]

    response = await client.post(WEEK, json={"days": DAYS, "keep": keep, "seed": 9})

    assert kept(response.json()["days"])[3] == keep[0]


async def test_plan_ahead_starts_in_local_time_before_dinner(
    client: AsyncClient,
) -> None:
    response = await client.post(
        WEEK, json={"days": DAYS, "dinner_time": "20:00", "cuisines": ["north-indian"]}
    )

    waits = [p for p in response.json()["days"] if p["plan_ahead"]]
    assert waits, "a north Indian week should soak a dal or chana"
    for plate in waits:
        start = plate["plan_ahead"]["starts_at"]
        assert len(start) == len("2026-12-07T20:00")
        assert plate["plan_ahead"]["wait_minutes"] >= 60


async def test_three_swaps_for_a_day(client: AsyncClient) -> None:
    week = (await client.post(WEEK, json={"days": DAYS})).json()["days"]

    response = await client.post(
        SWAPS,
        json={"days": DAYS, "date": DAYS[2], "part": "plate", "week": kept(week)},
    )

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 3
    assert all(r["plate"]["date"] == DAYS[2] for r in results)
    assert week[2]["main"]["id"] not in {r["plate"]["main"]["id"] for r in results}
    for result in results:
        assert result["reason"]["kind"] in {"reuses", "in_kitchen", "buy"}
        assert set(result["reason"]) == {"kind", "ingredients"}


async def test_a_side_swap_keeps_the_main(client: AsyncClient) -> None:
    week = (await client.post(WEEK, json={"days": DAYS})).json()["days"]
    with_carb = next(i for i, p in enumerate(week) if p["kind"] == "with_carb")

    response = await client.post(
        SWAPS,
        json={
            "days": DAYS,
            "date": DAYS[with_carb],
            "part": "side",
            "week": kept(week),
        },
    )

    main = week[with_carb]["main"]["id"]
    assert {r["plate"]["main"]["id"] for r in response.json()["results"]} == {main}


async def test_everyday_carb_recipes_exist(client: AsyncClient) -> None:
    for recipe_id in (PHULKA_ID, STEAMED_RICE_ID):
        response = await client.get(f"/api/v1/recipes/{recipe_id}")
        assert response.status_code == 200
        assert "rice-breads" in response.json()["courses"]


def test_protein_steps_match_the_planner() -> None:
    schema = PlanWeekRequest.model_json_schema()["properties"]["min_plate_protein_g"]
    steps = next(s["enum"] for s in schema["anyOf"] if "enum" in s)
    assert tuple(steps) == PROTEIN_STEPS


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"days": []}, "days"),
        ({"days": [*DAYS, "2026-12-14"]}, "days"),
        ({"days": [DAYS[0], DAYS[0]]}, "days"),
        ({"days": DAYS, "min_plate_protein_g": 22}, "min_plate_protein_g"),
        ({"days": DAYS, "dinner_time": "24:00"}, "dinner_time"),
        ({"days": DAYS, "dinner_time": "7pm"}, "dinner_time"),
        ({"days": DAYS, "seed": -1}, "seed"),
        ({"days": DAYS, "goal": "bulking"}, "goal"),
        ({"days": DAYS, "jain": True}, "jain"),
        ({"days": DAYS, "serves": 2}, "serves"),
        (
            {
                "days": DAYS,
                "keep": [
                    {"date": "2027-01-01", "main_id": str(PHULKA_ID)},
                ],
            },
            "keep",
        ),
    ],
)
async def test_a_bad_week_request_is_a_422(
    client: AsyncClient, body: dict[str, Any], field: str
) -> None:
    response = await client.post(WEEK, json=body)

    assert response.status_code == 422
    assert field in {e["field"].split(".")[0] for e in response.json()["errors"]}


async def test_a_swap_day_outside_the_week_is_a_422(client: AsyncClient) -> None:
    response = await client.post(
        SWAPS, json={"days": DAYS, "date": "2027-01-01", "part": "main"}
    )

    assert response.status_code == 422
    assert [e["field"] for e in response.json()["errors"]] == ["date"]


async def test_an_unknown_pantry_ingredient_is_a_422(client: AsyncClient) -> None:
    response = await client.post(
        WEEK, json={"days": DAYS, "ingredient_ids": ["unobtainium"]}
    )

    assert response.status_code == 422


async def test_plans_answer_only_post(client: AsyncClient) -> None:
    response = await client.get(WEEK)

    assert response.status_code == 405
