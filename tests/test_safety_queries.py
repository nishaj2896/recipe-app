"""scripts/safety_queries.py: food-safety questions asked of a running API."""

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "safety_queries.py"


@pytest.fixture(scope="module")
def script() -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("safety_queries", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["safety_queries"] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules["safety_queries"]


def entry(name: str, **changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": name,
        "diet": "vegan",
        "allergens": [],
        "gluten_free": True,
        "jain": True,
        "halal": True,
        "onion_garlic": False,
    }
    return base | changes


RECIPES = {
    "safe": entry("Plain Rice"),
    "chicken": entry(
        "Chicken Curry",
        diet="non_veg",
        jain=False,
        onion_garlic=True,
        allergens=["dairy"],
    ),
}


class FakeApi:
    """Answers every question with the cards it was given."""

    def __init__(self, cards: list[str], fit_total: int = 0) -> None:
        self.cards = cards
        self.fit_total = fit_total
        self.calls = 0

    def post(self, path: str, body: dict[str, Any]) -> Any:
        self.calls += 1
        return {"results": [{"id": c} for c in self.cards], "next_cursor": None}

    def get(self, path: str, query: dict[str, Any] | None = None) -> Any:
        self.calls += 1
        if path == "/api/v1/ingredients":
            return {"ingredients": [{"id": "rice"}]}
        offset = (query or {}).get("offset", 0)
        results = [{"id": c} for c in self.cards] if offset == 0 else []
        return {"results": results, "fit_total": self.fit_total}


def test_a_deck_that_keeps_every_rule_passes(script: ModuleType) -> None:
    assert script.check_decks(FakeApi(["safe"]), RECIPES, ["rice"]) == []


def test_a_deck_that_breaks_a_rule_is_named(script: ModuleType) -> None:
    problems = script.check_decks(FakeApi(["safe", "chicken"]), RECIPES, ["rice"])
    assert "Jain deck shows Chicken Curry" in problems
    assert "halal deck shows Chicken Curry" not in problems
    assert "dairy-free deck shows Chicken Curry" in problems


def test_an_empty_deck_is_a_problem(script: ModuleType) -> None:
    problems = script.check_decks(FakeApi([]), RECIPES, ["rice"])
    assert "vegan deck is empty" in problems


def test_search_must_put_exactly_the_fitting_recipes_first(script: ModuleType) -> None:
    right = script.check_search(FakeApi(["safe", "chicken"], fit_total=1), RECIPES)
    assert not [p for p in right if "vegan" in p]
    wrong = script.check_search(FakeApi(["chicken", "safe"], fit_total=1), RECIPES)
    assert "search 'paneer' vegan: says Chicken Curry fits" in wrong
    assert "search 'paneer' vegan: says Plain Rice does not fit" in wrong


def test_a_missing_ingredient_is_a_problem(script: ModuleType) -> None:
    ingredients = {
        "rice": {"retired": False},
        "salt": {"retired": False},
        "old": {"retired": True},
    }
    assert script.check_catalog(FakeApi([]), ingredients) == [
        "ingredient missing from the API: salt"
    ]
