#!/usr/bin/env python3
"""Shows what a change does to every food-safety answer (ADR-0026 rule 1).

    uv run python scripts/safety_diff.py snapshot [--data DIR] > snap.json
    uv run python scripts/safety_diff.py compare base.json head.json \
        [--markdown out.md] [--github-output FILE]

`snapshot` loads the catalog and recipe book with the app's own loader and
records, for every ingredient and recipe, the answers a person with a food
rule relies on: diet, allergens, Jain, halal, onion and garlic, gluten-free,
nutrition badges and the photo version. It imports `recipe_app` from the
first entry on PYTHONPATH, so CI runs it once with the base branch's code and
data and once with the pull request's: a change to the halal or onion lists
in code shows up the same way as a change to a data file.

`compare` writes a Markdown report and sorts every change into one of two
directions:

- **looser**: a recipe or ingredient is now shown to more people with a food
  rule (it became vegetarian, Jain or halal, lost an allergen, lost onion or
  garlic). A mistake here puts food in front of someone who can't eat it, so
  CI asks for a person to confirm it (the `safety-reviewed` label).
- **stricter**: shown to fewer people. Listed, never blocked.

New recipes and ingredients are listed with their answers. Nutrition badges
and photo changes are listed for review but never block.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA = 1

# Diet order, least to most restrictive for the eater (ADR-0002 rule 6).
DIET_RANK = {"vegan": 0, "vegetarian": 1, "egg": 2, "non_veg": 3}
DIET_WORD = {
    "vegan": "vegan",
    "vegetarian": "vegetarian",
    "egg": "egg",
    "non_veg": "non-veg",
}

# --------------------------------------------------------------------------
# snapshot


def snapshot(data_dir: Path) -> dict[str, Any]:
    """Every safety answer the app gives today, from the code on PYTHONPATH."""
    from recipe_app.domain import food_rules
    from recipe_app.domain.tags import Allergen
    from recipe_app.infra.data import load_catalog, load_recipes

    catalog = load_catalog(data_dir)
    recipes = load_recipes(catalog, data_dir)
    not_halal = food_rules.NOT_HALAL_IDS
    onion_garlic = food_rules.ONION_GARLIC_IDS
    gluten = frozenset({Allergen.GLUTEN})

    ingredients = {
        item.id: {
            "name": item.name,
            "diet": str(item.diet),
            "allergens": sorted(str(a) for a in item.allergens),
            "jain": item.jain,
            "halal": item.id not in not_halal,
            "onion_garlic": item.id in onion_garlic,
            "retired": item.retired,
        }
        for item in catalog.by_id.values()
    }
    book = {}
    for recipe in recipes:
        nutrition = recipe.nutrition
        book[str(recipe.id)] = {
            "name": recipe.name,
            "diet": str(recipe.diet),
            "allergens": sorted(str(a) for a in recipe.allergens),
            "gluten_free": Allergen.GLUTEN not in recipe.allergens_for(gluten),
            "jain": recipe.jain,
            "halal": not any(i.id in not_halal for i in recipe.ingredients),
            "onion_garlic": any(i.id in onion_garlic for i in recipe.ingredients),
            "badges": sorted(str(b) for b in nutrition.badges) if nutrition else [],
            "iron_rich": bool(nutrition and nutrition.iron_rich),
            "photo": recipe.image.version if recipe.image else None,
        }
    return {"schema": SCHEMA, "ingredients": ingredients, "recipes": book}


# --------------------------------------------------------------------------
# compare


@dataclass
class Change:
    name: str
    looser: list[str] = field(default_factory=list)
    stricter: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class Report:
    recipes: list[Change]
    ingredients: list[Change]
    new_recipes: list[tuple[str, Mapping[str, Any]]]
    new_ingredients: list[tuple[str, Mapping[str, Any]]]
    gone_recipes: list[str]
    gone_ingredients: list[str]

    @property
    def looser(self) -> bool:
        return any(c.looser for c in [*self.recipes, *self.ingredients]) or bool(
            self.gone_recipes or self.gone_ingredients
        )

    @property
    def digest(self) -> str:
        """Names every looser change, so a new push that adds one is seen."""
        lines = sorted(
            f"{c.name}: {'; '.join(c.looser)}"
            for c in [*self.recipes, *self.ingredients]
            if c.looser
        )
        lines += [f"gone: {name}" for name in self.gone_recipes]
        lines += [f"gone: {key}" for key in self.gone_ingredients]
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]

    @property
    def empty(self) -> bool:
        return not (
            self.recipes
            or self.ingredients
            or self.new_recipes
            or self.new_ingredients
            or self.gone_recipes
            or self.gone_ingredients
        )


def _rules(old: Mapping[str, Any], new: Mapping[str, Any], change: Change) -> None:
    """The answers shared by recipes and ingredients."""
    before, after = old["diet"], new["diet"]
    if DIET_RANK[after] < DIET_RANK[before]:
        change.looser.append(f"now {DIET_WORD[after]} (was {DIET_WORD[before]})")
    elif DIET_RANK[after] > DIET_RANK[before]:
        change.stricter.append(f"now {DIET_WORD[after]} (was {DIET_WORD[before]})")
    lost = sorted(set(old["allergens"]) - set(new["allergens"]))
    gained = sorted(set(new["allergens"]) - set(old["allergens"]))
    if lost:
        change.looser.append("no longer lists " + ", ".join(lost))
    if gained:
        change.stricter.append("now lists " + ", ".join(gained))
    for key, yes, no in (
        ("jain", "now Jain", "no longer Jain"),
        ("halal", "now halal", "no longer halal"),
    ):
        if new[key] and not old[key]:
            change.looser.append(yes)
        elif old[key] and not new[key]:
            change.stricter.append(no)
    if old["onion_garlic"] and not new["onion_garlic"]:
        change.looser.append("no longer has onion or garlic")
    elif new["onion_garlic"] and not old["onion_garlic"]:
        change.stricter.append("now has onion or garlic")


def _recipe_change(old: Mapping[str, Any], new: Mapping[str, Any]) -> Change:
    change = Change(new["name"])
    if old["name"] != new["name"]:
        change.notes.append(f"renamed from {old['name']}")
    _rules(old, new, change)
    if new["gluten_free"] and not old["gluten_free"]:
        change.looser.append("now gluten-free")
    elif old["gluten_free"] and not new["gluten_free"]:
        change.stricter.append("no longer gluten-free")
    for badge in sorted(set(new["badges"]) - set(old["badges"])):
        change.notes.append(f"gains the {badge} badge")
    for badge in sorted(set(old["badges"]) - set(new["badges"])):
        change.notes.append(f"loses the {badge} badge")
    if new["iron_rich"] != old["iron_rich"]:
        change.notes.append(
            "now iron-rich" if new["iron_rich"] else "no longer iron-rich"
        )
    if new["photo"] != old["photo"]:
        if old["photo"] is None:
            change.notes.append("photo added")
        elif new["photo"] is None:
            change.notes.append("photo removed")
        else:
            change.notes.append("photo replaced")
    return change


def _ingredient_change(
    key: str, old: Mapping[str, Any], new: Mapping[str, Any]
) -> Change:
    change = Change(f"{new['name']} (`{key}`)")
    if old["name"] != new["name"]:
        change.notes.append(f"renamed from {old['name']}")
    _rules(old, new, change)
    if new["retired"] and not old["retired"]:
        change.notes.append("retired")
    return change


def compare(base: Mapping[str, Any], head: Mapping[str, Any]) -> Report:
    for side in (base, head):
        if side.get("schema") != SCHEMA:
            raise SystemExit(f"unknown snapshot schema: {side.get('schema')!r}")
    recipes: list[Change] = []
    old_r, new_r = base["recipes"], head["recipes"]
    for key in sorted(old_r.keys() & new_r.keys(), key=lambda k: new_r[k]["name"]):
        change = _recipe_change(old_r[key], new_r[key])
        if change.looser or change.stricter or change.notes:
            recipes.append(change)
    ingredients: list[Change] = []
    old_i, new_i = base["ingredients"], head["ingredients"]
    for key in sorted(old_i.keys() & new_i.keys()):
        change = _ingredient_change(key, old_i[key], new_i[key])
        if change.looser or change.stricter or change.notes:
            ingredients.append(change)
    return Report(
        recipes=recipes,
        ingredients=ingredients,
        new_recipes=sorted(
            ((new_r[k]["name"], new_r[k]) for k in new_r.keys() - old_r.keys()),
            key=lambda pair: pair[0],
        ),
        new_ingredients=sorted(
            ((k, new_i[k]) for k in new_i.keys() - old_i.keys()),
            key=lambda pair: pair[0],
        ),
        gone_recipes=sorted(old_r[k]["name"] for k in old_r.keys() - new_r.keys()),
        gone_ingredients=sorted(old_i.keys() - new_i.keys()),
    )


# --------------------------------------------------------------------------
# report

MARKER = "<!-- food-safety-diff -->"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _answers(entry: Mapping[str, Any]) -> str:
    words = [DIET_WORD[entry["diet"]]]
    # An ingredient's Jain flag only speaks for plants (ADR-0012 rule 2).
    if entry.get("jain") and DIET_RANK[entry["diet"]] <= DIET_RANK["vegetarian"]:
        words.append("Jain")
    if entry.get("halal"):
        words.append("halal")
    if not entry.get("onion_garlic"):
        words.append("no onion/garlic")
    if entry.get("gluten_free"):
        words.append("gluten-free")
    allergens = entry.get("allergens") or []
    words.append("allergens: " + (", ".join(allergens) if allergens else "none"))
    return "; ".join(words)


def _table(changes: Iterable[Change], *, looser: bool) -> list[str]:
    rows = ["| Name | Change |", "| --- | --- |"]
    for change in changes:
        found = change.looser if looser else change.stricter
        if found:
            rows.append(f"| {_cell(change.name)} | {_cell('; '.join(found))} |")
    return rows if len(rows) > 2 else []


def render(report: Report, *, title: str = "Food-safety diff") -> str:
    lines = [MARKER, f"<!-- looser-digest: {report.digest} -->", f"## {title}", ""]
    if report.empty:
        lines.append("No recipe or ingredient changes any food-safety answer.")
        return "\n".join(lines) + "\n"
    every = [*report.recipes, *report.ingredients]
    n_loose = sum(1 for c in every if c.looser)
    n_strict = sum(1 for c in every if c.stricter)
    lines.append(
        f"{n_loose} now shown to more people with a food rule, "
        f"{n_strict} to fewer; {len(report.new_recipes)} new recipes, "
        f"{len(report.new_ingredients)} new ingredients."
    )
    lines.append("")
    if report.looser:
        lines += [
            "### Shown to more people: a person confirms each line",
            "",
            "A mistake here shows food to someone who can't eat it. Check each "
            "line, then add the `safety-reviewed` label.",
            "",
        ]
        lines += _table(report.recipes, looser=True)
        if any(c.looser for c in report.ingredients):
            lines += [
                "",
                "Ingredients (every recipe that uses one changes with it):",
                "",
            ]
            lines += _table(report.ingredients, looser=True)
        if report.gone_recipes or report.gone_ingredients:
            gone = [*report.gone_recipes, *(f"`{i}`" for i in report.gone_ingredients)]
            lines += [
                "",
                "Removed (published ids are never deleted): " + ", ".join(gone),
            ]
        lines.append("")
    stricter = _table(report.recipes, looser=False) + (
        ["", "Ingredients:", "", *_table(report.ingredients, looser=False)]
        if any(c.stricter for c in report.ingredients)
        else []
    )
    if stricter:
        lines += ["### Shown to fewer people", "", *stricter, ""]
    notes = [c for c in every if c.notes]
    if notes:
        lines += [
            "### Badges, photos and names",
            "",
            "| Name | Change |",
            "| --- | --- |",
        ]
        lines += [f"| {_cell(c.name)} | {_cell('; '.join(c.notes))} |" for c in notes]
        lines.append("")
    if report.new_ingredients:
        lines += [
            "<details><summary>New ingredients "
            f"({len(report.new_ingredients)})</summary>",
            "",
            "| Ingredient | Answers |",
            "| --- | --- |",
        ]
        lines += [
            f"| {_cell(e['name'])} (`{i}`) | {_cell(_answers(e))} |"
            for i, e in report.new_ingredients
        ]
        lines += ["", "</details>", ""]
    if report.new_recipes:
        lines += [
            f"<details><summary>New recipes ({len(report.new_recipes)})</summary>",
            "",
            "| Recipe | Answers |",
            "| --- | --- |",
        ]
        lines += [
            f"| {_cell(n)} | {_cell(_answers(e))} |" for n, e in report.new_recipes
        ]
        lines += ["", "</details>", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# command line


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Show what a change does to every food-safety answer."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot", help="print every safety answer as JSON")
    snap.add_argument("--data", type=Path, default=Path("data"))
    comp = sub.add_parser("compare", help="report what changed between two snapshots")
    comp.add_argument("base", type=Path)
    comp.add_argument("head", type=Path)
    comp.add_argument("--markdown", type=Path, help="write the report here")
    comp.add_argument("--title", default="Food-safety diff")
    comp.add_argument(
        "--github-output",
        type=Path,
        help="append looser, digest and empty for later workflow steps",
    )
    args = parser.parse_args(argv)

    if args.command == "snapshot":
        json.dump(snapshot(args.data), sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
        return 0

    report = compare(
        json.loads(args.base.read_text()), json.loads(args.head.read_text())
    )
    text = render(report, title=args.title)
    if args.markdown:
        args.markdown.write_text(text)
    else:
        sys.stdout.write(text)
    if args.github_output:
        with args.github_output.open("a") as out:
            out.write(f"looser={'true' if report.looser else 'false'}\n")
            out.write(f"digest={report.digest}\n")
            out.write(f"empty={'true' if report.empty else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
