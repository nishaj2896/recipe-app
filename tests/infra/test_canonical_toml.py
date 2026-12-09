"""The recipe files are in canonical form (ADR-0028, phase 0)."""

import json
import tomllib
from pathlib import Path

import pytest

from recipe_app.infra.canonical_toml import (
    CanonicalError,
    format_recipe_file,
    format_recipes_dir,
)

RECIPES = Path(__file__).resolve().parents[2] / "data" / "recipes"


def test_every_recipe_file_is_in_canonical_form() -> None:
    differ = [
        name
        for name, text in format_recipes_dir(RECIPES).items()
        if (RECIPES / name).read_text(encoding="utf-8") != text
    ]
    assert differ == [], (
        "run `uv run python scripts/format_recipes.py` to write these in "
        f"canonical form: {differ}"
    )


def test_the_canonical_form_keeps_every_value_and_its_type() -> None:
    for name, text in format_recipes_dir(RECIPES).items():
        original = tomllib.loads((RECIPES / name).read_text(encoding="utf-8"))
        # json.dumps tells 1 from 1.0 and True from 1, which == does not.
        assert json.dumps(tomllib.loads(text), sort_keys=True) == json.dumps(
            original, sort_keys=True
        ), name


def test_writing_is_stable() -> None:
    for name, text in format_recipes_dir(RECIPES).items():
        recipes = tomllib.loads(text)["recipe"]
        names = {r["id"]: r["name"] for r in recipes}
        again = format_recipe_file(recipes, names)
        # Pairings in other files get "?" here, so compare everything else.
        strip = [line.split("  # ")[0] for line in again.split("\n")]
        assert strip == [line.split("  # ")[0] for line in text.split("\n")], name


RECIPE = {
    "steps": ['Say "hello"\\ then stir.', "Serve."],
    "ingredients": [
        {"unit": "g", "amount": 0.5, "id": "salt"},
        {"to_taste": True, "id": "pepper"},
    ],
    "name": "Test Dish",
    "pairs_with": ["b"],
    "id": "a",
    "serves": 2,
    "cuisine": "thai",
    "image": {"alt": "A dish", "sizes": [400, 800], "version": "0123456789ab"},
    "plan_ahead": {"note": "chill for 6 hours", "wait_minutes": 360},
}


def test_layout() -> None:
    assert format_recipe_file([RECIPE], {"b": "Other Dish"}) == (
        "[[recipe]]\n"
        'id = "a"\n'
        'name = "Test Dish"\n'
        "serves = 2\n"
        'plan_ahead = { wait_minutes = 360, note = "chill for 6 hours" }\n'
        'image = { version = "0123456789ab", sizes = [400, 800], alt = "A dish" }\n'
        'cuisine = "thai"\n'
        'pairs_with = ["b"]  # Other Dish\n'
        "ingredients = [\n"
        '  { id = "salt", amount = 0.5, unit = "g" },\n'
        '  { id = "pepper", to_taste = true },\n'
        "]\n"
        "steps = [\n"
        '  "Say \\"hello\\"\\\\ then stir.",\n'
        '  "Serve.",\n'
        "]\n"
    )
    assert tomllib.loads(format_recipe_file([RECIPE], {}))["recipe"] == [RECIPE]


def test_recipes_are_separated_by_one_blank_line() -> None:
    text = format_recipe_file([{"id": "a"}, {"id": "b"}], {})
    assert text == '[[recipe]]\nid = "a"\n\n[[recipe]]\nid = "b"\n'


@pytest.mark.parametrize(
    "recipe",
    [
        {"id": "a", "colour": "red"},
        {"id": "a", "image": {"version": "x", "caption": "y"}},
        {"id": "a", "serves": float("nan")},
    ],
)
def test_refuses_what_it_has_no_place_for(recipe: dict[str, object]) -> None:
    with pytest.raises(CanonicalError):
        format_recipe_file([recipe], {})
