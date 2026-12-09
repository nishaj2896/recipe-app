"""The data files are in canonical form (ADR-0028, phase 0)."""

import json
import tomllib
from pathlib import Path

import pytest

from recipe_app.infra.canonical_toml import (
    CATALOG_TABLES,
    CanonicalError,
    comparable,
    format_catalog_file,
    format_data_dir,
    format_recipe_file,
    format_recipes_dir,
)

DATA = Path(__file__).resolve().parents[2] / "data"
RECIPES = DATA / "recipes"


def test_every_data_file_is_in_canonical_form() -> None:
    differ = [
        name
        for name, text in format_data_dir(DATA).items()
        if (DATA / name).read_text(encoding="utf-8") != text
    ]
    assert differ == [], (
        "run `uv run python scripts/format_data.py` to write these in "
        f"canonical form: {differ}"
    )


@pytest.mark.parametrize("name", sorted(CATALOG_TABLES))
def test_the_catalog_files_keep_every_value_and_its_type(name: str) -> None:
    original = tomllib.loads((DATA / name).read_text(encoding="utf-8"))
    text = format_catalog_file(name, original)
    assert comparable(tomllib.loads(text)) == comparable(original)


def test_nutrients_and_weights_are_written_sorted() -> None:
    weights = {
        "weight": [
            {"id": "b", "unit": "cup", "grams": 1},
            {"id": "a", "unit": "tbsp", "grams": 2},
            {"id": "a", "unit": "cup", "grams": 3},
        ]
    }
    text = format_catalog_file("unit-weights.v1.toml", weights)
    rows = tomllib.loads(text)["weight"]
    assert [(r["id"], r["unit"]) for r in rows] == [
        ("a", "cup"),
        ("a", "tbsp"),
        ("b", "cup"),
    ]


def test_catalog_layout() -> None:
    tables = {
        "ingredient": [
            {"jain": False, "diet": "vegan", "name": "X", "id": "x", "class": "A"},
        ],
        "category": [{"position": 10, "name": "C", "id": "c"}],
    }
    assert format_catalog_file("ingredients.v1.toml", tables) == (
        '[[category]]\nid = "c"\nname = "C"\nposition = 10\n\n'
        '[[ingredient]]\nid = "x"\nname = "X"\nclass = "A"\ndiet = "vegan"\n'
        "jain = false\n"
    )


@pytest.mark.parametrize(
    ("name", "tables"),
    [
        ("other.toml", {}),
        ("ingredients.v1.toml", {"spice": []}),
        ("unit-weights.v1.toml", {"weight": [{"id": "a", "colour": "red"}]}),
    ],
)
def test_catalog_refuses_what_it_has_no_place_for(
    name: str, tables: dict[str, object]
) -> None:
    with pytest.raises(CanonicalError):
        format_catalog_file(name, tables)


def test_the_canonical_form_keeps_every_value_and_its_type() -> None:
    for name, text in format_recipes_dir(RECIPES).items():
        original = tomllib.loads((RECIPES / name).read_text(encoding="utf-8"))
        # json.dumps tells 1 from 1.0 and True from 1, which == does not.
        assert json.dumps(tomllib.loads(text), sort_keys=True) == json.dumps(
            original, sort_keys=True
        ), name


def test_writing_is_stable() -> None:
    texts = format_recipes_dir(RECIPES)
    parsed = {name: tomllib.loads(text)["recipe"] for name, text in texts.items()}
    names = {r["id"]: r["name"] for recipes in parsed.values() for r in recipes}
    for name, recipes in parsed.items():
        assert format_recipe_file(recipes, names) == texts[name], name


def test_strings_escape_what_toml_forbids_raw() -> None:
    recipe = {"id": "a", "name": 'x\x7fy "q" \\ \t\n\u0001 \u0085 é'}
    text = format_recipe_file([recipe], {})
    assert "\x7f" not in text
    assert tomllib.loads(text)["recipe"] == [recipe]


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
    assert tomllib.loads(format_recipe_file([RECIPE], {"b": "B"}))["recipe"] == [RECIPE]


def test_recipes_are_separated_by_one_blank_line() -> None:
    text = format_recipe_file([{"id": "a"}, {"id": "b"}], {})
    assert text == '[[recipe]]\nid = "a"\n\n[[recipe]]\nid = "b"\n'


@pytest.mark.parametrize(
    "recipe",
    [
        {"id": "a", "colour": "red"},
        {"id": "a", "image": {"version": "x", "caption": "y"}},
        {"id": "a", "serves": float("nan")},
        {"id": "a", "pairs_with": ["nowhere"]},
    ],
)
def test_refuses_what_it_has_no_place_for(recipe: dict[str, object]) -> None:
    with pytest.raises(CanonicalError):
        format_recipe_file([recipe], {})
