"""The admin's food-rule answers agree with CI's food-safety diff."""

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from recipe_app.admin.answers import compare_answers, recipe_answers
from recipe_app.admin.diff import diff_documents
from recipe_app.infra.data import load_catalog, load_nutrition
from recipe_app.infra.documents import load_documents
from tests.domain.factories import DATA_DIR

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "safety_diff.py"


@pytest.fixture(scope="module")
def script() -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("safety_diff", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["safety_diff"] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules["safety_diff"]


def test_every_recipe_gets_the_answers_ci_records(script: ModuleType) -> None:
    snapshot = script.snapshot(DATA_DIR)["recipes"]
    catalog, nutrition = load_catalog(DATA_DIR), load_nutrition(DATA_DIR)
    documents = load_documents(DATA_DIR).recipes
    assert len(documents) == len(snapshot)
    for item in documents:
        assert recipe_answers(item.document, catalog, nutrition) == snapshot[item.id]


def answers(**changes: Any) -> dict[str, Any]:
    return {
        "name": "Paneer Tikka",
        "diet": "vegetarian",
        "allergens": ["dairy"],
        "gluten_free": True,
        "jain": False,
        "halal": True,
        "onion_garlic": True,
        "badges": ["high-protein"],
        "iron_rich": False,
        "photo": "abc",
        **changes,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"diet": "vegan"},
        {"diet": "non_veg"},
        {"allergens": []},
        {"allergens": ["dairy", "tree-nuts"]},
        {"jain": True},
        {"halal": False},
        {"onion_garlic": False},
        {"gluten_free": False},
        {"badges": []},
        {"iron_rich": True},
        {"photo": "def"},
        {"photo": None},
    ],
)
def test_changes_are_sorted_as_ci_sorts_them(
    script: ModuleType, changes: dict[str, Any]
) -> None:
    old, new = answers(), answers(**changes)
    mine = compare_answers(old, new)
    theirs = script._recipe_change(old, new)
    assert (mine.looser, mine.stricter, mine.notes) == (
        theirs.looser,
        theirs.stricter,
        theirs.notes,
    )


ANSWERS = st.fixed_dictionaries(
    {
        "name": st.just("Paneer Tikka"),
        "diet": st.sampled_from(["vegan", "vegetarian", "egg", "non_veg"]),
        "allergens": st.lists(
            st.sampled_from(["dairy", "eggs", "gluten", "peanuts", "soy", "tree-nuts"]),
            unique=True,
        ),
        "gluten_free": st.booleans(),
        "jain": st.booleans(),
        "halal": st.booleans(),
        "onion_garlic": st.booleans(),
        "badges": st.lists(
            st.sampled_from(["high-protein", "high-fibre", "balanced-carbs"]),
            unique=True,
        ),
        "iron_rich": st.booleans(),
        "photo": st.none() | st.sampled_from(["abc", "def"]),
    }
)


@settings(max_examples=500, deadline=None)
@given(old=ANSWERS, new=ANSWERS)
def test_any_change_is_judged_as_ci_judges_it(
    script: ModuleType, old: dict[str, Any], new: dict[str, Any]
) -> None:
    mine = compare_answers(old, new)
    theirs = script._recipe_change(old, new)
    assert (mine.looser, mine.stricter, mine.notes) == (
        theirs.looser,
        theirs.stricter,
        theirs.notes,
    )


def test_the_diff_lists_changed_fields_items_and_steps() -> None:
    old = {
        "name": "Carrot Poriyal",
        "cook_minutes": 10,
        "ingredients": [{"id": "carrot", "amount": 4}, {"id": "coconut"}],
        "steps": ["Chop.", "Cook."],
    }
    new = {
        "name": "Carrot Poriyal",
        "cook_minutes": 8,
        "ingredients": [{"id": "carrot", "amount": 4}],
        "steps": ["Grate.", "Cook.", "Serve."],
        "moods": ["light"],
    }
    assert [(c.field, c.old, c.new) for c in diff_documents(old, new)] == [
        ("cook_minutes", 10, 8),
        ("moods", None, ["light"]),
        ("ingredients[1]", {"id": "coconut"}, None),
        ("steps[0]", "Chop.", "Grate."),
        ("steps[2]", None, "Serve."),
    ]
