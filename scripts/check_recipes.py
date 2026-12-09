#!/usr/bin/env python3
"""Checks a batch of new recipes before it goes into data/recipes.

    uv run python scripts/check_recipes.py new-batch.toml [more.toml ...]

Each file is loaded together with every recipe already in data/recipes, by
the same loader the app runs at startup, so unknown ingredients, amounts
written into steps, missing cuisine/course/mood, clashing ids, names or
aliases and bad pairings all show up. A file with the same name as one in
data/recipes replaces it, so an edited file can be checked too.

On top of the loader it checks the house style that the loader can't:

- ERROR (exit status 1): anything the loader rejects, and names not in the
  stored title case (ADR-0008 rule 9).
- WARN (a person decides): temperatures not written like "180°C", fewer than
  6 steps, steps with 4 or more sentences (one action per step), a wait of an
  hour or more in the steps with no plan_ahead (ADR-0009), a recipe whose
  first course is a main, soup, starter, side, rice or bread with no
  pairs_with (ADR-0012 rule 8), and a
  name close to an existing recipe's.

After it passes, run the full test suite (`uv run pytest`, with
TEST_DATABASE_URL set): some tests walk the whole seed and grow with it.
"""

import argparse
import difflib
import re
import sys
import tomllib
from pathlib import Path

from recipe_app.domain.book import parse_recipe_book
from recipe_app.domain.names import name_problem
from recipe_app.domain.normalization import search_key
from recipe_app.domain.recipe import RecipeError
from recipe_app.infra.data import load_catalog

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

MIN_STEPS = 6
MAX_SENTENCES = 3
PAIRED_COURSES = {"mains", "soups", "snacks-starters", "sides", "rice-breads"}
SIMILAR_NAME = 0.88

_TEMPERATURE = re.compile(r"\d\s+°C|°F")
_SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
_LONG_WAIT = re.compile(
    r"\b(?:overnight|\d+(?:\.\d+)?\s*(?:to\s*\d+(?:\.\d+)?\s*)?hours?)\b"
    # Wait verbs only: not "the rest of", "bay leaves" or "chilli".
    r"|\b(?:leave|leaving|rest(?!\s+of\b)(?:s|ed|ing)?|chill(?!i)\w*|soak\w*"
    r"|marinat\w*|ris(?:e|es|en|ing)|cool\w*|set|setting|freez\w*|prov(?:e|es|ed|en|ing))\b"
    r"[^.]*?\b(?:[6-9]\d|1\d\d)\s*minutes",
    re.IGNORECASE,
)
_COOKING = re.compile(
    r"\b(?:simmer|bake|roast|cook|boil|braise|stew|steam)\w*\b", re.IGNORECASE
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+", type=Path, help="new recipe files")
    args = parser.parse_args(argv)

    errors, warnings = check(args.files)
    for line in errors:
        print(f"ERROR {line}")
    for line in warnings:
        print(f"WARN  {line}")
    print(f"{len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def check(paths: list[Path]) -> tuple[list[str], list[str]]:
    """Every error and warning for the recipes in `paths`."""
    new = {path.name: path.read_bytes() for path in paths}
    existing = {
        path.name: path.read_bytes()
        for path in sorted((DATA_DIR / "recipes").glob("*.toml"))
        if path.name not in new
    }
    catalog = load_catalog(DATA_DIR)
    errors: list[str] = []
    try:
        parse_recipe_book(list((existing | new).items()), catalog)
    except RecipeError as error:
        errors.extend(error.problems)

    old_names = {
        search_key(row["name"]): row["name"]
        for raw in existing.values()
        for row in tomllib.loads(raw.decode("utf-8")).get("recipe", [])
        if isinstance(row.get("name"), str)
    }
    warnings: list[str] = []
    for file_name, raw in new.items():
        try:
            rows = tomllib.loads(raw.decode("utf-8")).get("recipe", [])
        except (UnicodeDecodeError, tomllib.TOMLDecodeError):
            continue  # the loader has already reported it
        for row in rows:
            name = row.get("name")
            if not isinstance(name, str):
                continue
            where = f"{file_name} {name!r}:"
            if problem := name_problem(name):
                errors.append(f"{where} {problem}")
            warnings.extend(f"{where} {w}" for w in _style(row, old_names))
    return errors, warnings


def _style(row: dict[str, object], old_names: dict[str, str]) -> list[str]:
    """House-style warnings for one recipe the loader has no rule for."""
    found: list[str] = []
    raw_steps = row.get("steps")
    steps = (
        [s for s in raw_steps if isinstance(s, str)]
        if isinstance(raw_steps, list)
        else []
    )
    if len(steps) < MIN_STEPS:
        found.append(f"only {len(steps)} steps; the house style is one action each")
    for number, step in enumerate(steps, start=1):
        if _TEMPERATURE.search(step):
            found.append(f"step {number} writes a temperature not as '180°C'")
        if len(_SENTENCE_END.findall(step)) > MAX_SENTENCES:
            found.append(f"step {number} has 4 or more sentences; split it")
    if "plan_ahead" not in row:
        waits = [
            m.group(0)
            for s in steps
            for m in _LONG_WAIT.finditer(s)
            if not _COOKING.search(s[max(0, m.start() - 60) : m.start()])
        ]
        if waits:
            found.append(f"mentions {waits[0]!r} but has no plan_ahead")
    courses = row.get("courses") or []
    first = courses[0] if isinstance(courses, list) and courses else None
    if "pairs_with" not in row and first in PAIRED_COURSES:
        found.append("no pairs_with")
    name = str(row["name"])
    close = difflib.get_close_matches(search_key(name), old_names, 1, SIMILAR_NAME)
    if close and close[0] != search_key(name):
        found.append(f"name is close to existing {old_names[close[0]]!r}")
    return found


if __name__ == "__main__":
    sys.exit(main())
