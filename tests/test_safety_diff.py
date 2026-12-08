"""scripts/safety_diff.py: what a change does to every food-safety answer."""

import importlib.util
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.domain.factories import DATA_DIR

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "safety_diff.py"


@pytest.fixture(scope="module")
def script() -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("safety_diff", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look their module up by name.
    sys.modules["safety_diff"] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules["safety_diff"]


def recipe(**changes: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": "Paneer Tikka",
        "diet": "vegetarian",
        "allergens": ["dairy"],
        "gluten_free": True,
        "jain": False,
        "halal": True,
        "onion_garlic": True,
        "badges": ["high-protein"],
        "iron_rich": False,
        "photo": "v1",
    }
    return entry | changes


def ingredient(**changes: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": "Paneer",
        "diet": "vegetarian",
        "allergens": ["dairy"],
        "jain": True,
        "halal": True,
        "onion_garlic": False,
        "retired": False,
    }
    return entry | changes


def snap(
    recipes: dict[str, Any] | None = None, ingredients: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {"schema": 1, "recipes": recipes or {}, "ingredients": ingredients or {}}


def test_nothing_changed_says_so(script: ModuleType) -> None:
    same = snap({"r1": recipe()}, {"paneer": ingredient()})
    report = script.compare(same, same)
    assert report.empty
    assert not report.looser
    assert "No recipe or ingredient changes" in script.render(report)


@pytest.mark.parametrize(
    ("before", "after", "words"),
    [
        ({"diet": "egg"}, {"diet": "vegetarian"}, "now vegetarian (was egg)"),
        ({"allergens": ["dairy", "tree-nuts"]}, {}, "no longer lists tree-nuts"),
        ({}, {"jain": True}, "now Jain"),
        ({"halal": False}, {}, "now halal"),
        ({}, {"onion_garlic": False}, "no longer has onion or garlic"),
        ({"gluten_free": False}, {}, "now gluten-free"),
    ],
)
def test_a_recipe_shown_to_more_people_needs_a_person(
    script: ModuleType, before: dict[str, Any], after: dict[str, Any], words: str
) -> None:
    report = script.compare(
        snap({"r1": recipe(**before)}), snap({"r1": recipe(**after)})
    )
    assert report.looser
    assert report.recipes[0].looser == [words]
    text = script.render(report)
    assert "a person confirms each line" in text
    assert f"| Paneer Tikka | {words} |" in text


@pytest.mark.parametrize(
    ("before", "after", "words"),
    [
        ({}, {"diet": "egg"}, "now egg (was vegetarian)"),
        ({}, {"allergens": ["dairy", "gluten"]}, "now lists gluten"),
        ({"jain": True}, {}, "no longer Jain"),
        ({}, {"halal": False}, "no longer halal"),
        ({"onion_garlic": False}, {}, "now has onion or garlic"),
    ],
)
def test_a_recipe_shown_to_fewer_people_never_blocks(
    script: ModuleType, before: dict[str, Any], after: dict[str, Any], words: str
) -> None:
    report = script.compare(
        snap({"r1": recipe(**before)}), snap({"r1": recipe(**after)})
    )
    assert not report.looser
    assert report.recipes[0].stricter == [words]
    assert "### Shown to fewer people" in script.render(report)


def test_an_ingredient_losing_an_allergen_needs_a_person(script: ModuleType) -> None:
    report = script.compare(
        snap(ingredients={"paneer": ingredient()}),
        snap(ingredients={"paneer": ingredient(allergens=[])}),
    )
    assert report.looser
    assert "| Paneer (`paneer`) | no longer lists dairy |" in script.render(report)


def test_an_ingredient_leaving_the_halal_rule_needs_a_person(
    script: ModuleType,
) -> None:
    report = script.compare(
        snap(ingredients={"gelatin": ingredient(name="Gelatin", halal=False)}),
        snap(ingredients={"gelatin": ingredient(name="Gelatin")}),
    )
    assert report.looser
    assert report.ingredients[0].looser == ["now halal"]


def test_a_removed_recipe_needs_a_person(script: ModuleType) -> None:
    report = script.compare(snap({"r1": recipe()}), snap())
    assert report.looser
    assert "Removed (published ids are never deleted): Paneer Tikka" in script.render(
        report
    )


def test_badges_and_photos_are_listed_but_never_block(script: ModuleType) -> None:
    report = script.compare(
        snap({"r1": recipe()}),
        snap({"r1": recipe(badges=["source-of-protein"], photo="v2", iron_rich=True)}),
    )
    assert not report.looser
    assert report.recipes[0].notes == [
        "gains the source-of-protein badge",
        "loses the high-protein badge",
        "now iron-rich",
        "photo replaced",
    ]


def test_new_recipes_and_ingredients_are_listed_with_their_answers(
    script: ModuleType,
) -> None:
    report = script.compare(
        snap(),
        snap(
            {"r1": recipe(jain=True, onion_garlic=False)},
            {
                "clam-meat": ingredient(
                    name="Clam meat", diet="non_veg", allergens=["molluscs"]
                )
            },
        ),
    )
    assert not report.looser
    text = script.render(report)
    assert (
        "| Paneer Tikka | vegetarian; Jain; halal; no onion/garlic; gluten-free; "
        "allergens: dairy |" in text
    )
    # A non-veg ingredient is never called Jain.
    assert (
        "| Clam meat (`clam-meat`) | non-veg; halal; no onion/garlic; "
        "allergens: molluscs |" in text
    )


def test_a_pipe_in_a_name_cannot_break_the_table(script: ModuleType) -> None:
    report = script.compare(
        snap({"r1": recipe(name="A | B")}),
        snap({"r1": recipe(name="A | B", halal=False)}),
    )
    assert "| A \\| B | no longer halal |" in script.render(report)


def test_an_unknown_schema_stops(script: ModuleType) -> None:
    with pytest.raises(SystemExit, match="schema"):
        script.compare({"schema": 2}, snap())


def test_the_command_line_writes_the_report_and_the_output(
    script: ModuleType, tmp_path: Path
) -> None:
    base, head = tmp_path / "base.json", tmp_path / "head.json"
    base.write_text(json.dumps(snap({"r1": recipe(halal=False)})))
    head.write_text(json.dumps(snap({"r1": recipe()})))
    out, markdown = tmp_path / "out", tmp_path / "report.md"
    code = script.main(
        [
            "compare",
            str(base),
            str(head),
            "--markdown",
            str(markdown),
            "--github-output",
            str(out),
        ]
    )
    assert code == 0
    lines = out.read_text().splitlines()
    assert lines[0] == "looser=true"
    assert re.fullmatch(r"digest=[0-9a-f]{16}", lines[1])
    assert lines[2] == "empty=false"
    assert markdown.read_text().startswith(script.MARKER)


def test_the_snapshot_covers_every_recipe_and_ingredient(script: ModuleType) -> None:
    taken = script.snapshot(DATA_DIR)
    assert taken["schema"] == script.SCHEMA
    tomls = list((DATA_DIR / "recipes").glob("*.toml"))
    assert len(taken["recipes"]) > 40 * len(tomls) / 10
    some = next(iter(taken["recipes"].values()))
    assert set(some) == {
        "name",
        "diet",
        "allergens",
        "gluten_free",
        "jain",
        "halal",
        "onion_garlic",
        "badges",
        "iron_rich",
        "photo",
    }
    # Compared with itself, the real book changes nothing.
    assert script.compare(taken, taken).empty


def test_the_digest_changes_only_with_the_looser_lines(script: ModuleType) -> None:
    base = snap({"r1": recipe(halal=False), "r2": recipe(name="Dal")})
    one = script.compare(base, snap({"r1": recipe(), "r2": recipe(name="Dal")}))
    same = script.compare(
        base, snap({"r1": recipe(photo="v2"), "r2": recipe(name="Dal", halal=False)})
    )
    more = script.compare(
        base, snap({"r1": recipe(), "r2": recipe(name="Dal", jain=True)})
    )
    # Same looser line, plus a photo and a stricter change: the same digest.
    assert one.digest == same.digest
    assert one.digest != more.digest
    assert f"<!-- looser-digest: {one.digest} -->" in script.render(one)


def test_gluten_free_follows_gluten_alone(script: ModuleType) -> None:
    by_name = {r["name"]: r for r in script.snapshot(DATA_DIR)["recipes"].values()}
    # Other allergens don't take a recipe off the gluten-free list.
    assert by_name["Palak Paneer"]["gluten_free"]
    assert by_name["Palak Paneer"]["allergens"] == ["dairy"]
    assert not by_name["Butter Naan"]["gluten_free"]
