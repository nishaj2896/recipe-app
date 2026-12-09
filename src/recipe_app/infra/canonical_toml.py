"""The one way a recipe file is written (ADR-0028, phase 0).

Every file in `data/recipes/` is exactly what `format_recipe_file` writes for
the recipes it holds: fixed key order, one layout, no hand-written comments.
Each `pairs_with` line ends in a comment naming the recipes it points at;
the writer generates it from the recipes themselves, so it is always right.
The same function will write the private mirror once the database is the
source (ADR-0028 rule 7), so a database export can be compared with the files
byte for byte.

It works on the parsed TOML (the plain dicts `tomllib` returns), not on the
domain types, so it writes back exactly the values the file holds and nothing
the domain derives.
"""

import json
import math
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# Top-level keys of a recipe, in the order they are written.
RECIPE_KEYS: tuple[str, ...] = (
    "id",
    "name",
    "serves",
    "prep_minutes",
    "cook_minutes",
    "plan_ahead",
    "image",
    "cuisine",
    "courses",
    "moods",
    "weather",
    "also_known_as",
    "pairs_with",
    "ingredients",
    "steps",
)
# Keys of the inline tables, in the order they are written.
INLINE_KEYS: Mapping[str, tuple[str, ...]] = {
    "plan_ahead": ("wait_minutes", "note"),
    "image": ("version", "sizes", "alt"),
    "ingredients": ("id", "amount", "unit", "nutrients", "to_taste"),
}
# Arrays written one item per line; every other array stays on one line.
MULTILINE = frozenset({"ingredients", "steps"})


class CanonicalError(ValueError):
    """A recipe holds a key or value the canonical form can't write."""


def format_recipe_file(
    recipes: Sequence[Mapping[str, Any]], names: Mapping[str, str]
) -> str:
    """The canonical text of a recipe file holding `recipes`, in this order.

    `names` maps every recipe id to its name, for the `pairs_with` comments.
    It must cover the whole published state: a recipe's text depends on the
    names of the recipes it pairs with (ADR-0028 rule 10, phase 0).
    """
    return "\n".join(_recipe(recipe, names) for recipe in recipes)


def format_recipes_dir(directory: Path) -> dict[str, str]:
    """The canonical text of every `*.toml` file in `directory`, by file name.

    Pairing names come from every file in the directory together, since a
    recipe may pair with one in another file.
    """
    files = {
        path.name: tomllib.loads(path.read_text(encoding="utf-8")).get("recipe", [])
        for path in sorted(directory.glob("*.toml"))
    }
    names = {
        recipe["id"]: recipe["name"] for recipes in files.values() for recipe in recipes
    }
    return {name: format_recipe_file(recipes, names) for name, recipes in files.items()}


def _recipe(recipe: Mapping[str, Any], names: Mapping[str, str]) -> str:
    unknown = set(recipe) - set(RECIPE_KEYS)
    if unknown:
        raise CanonicalError(
            f"recipe {recipe.get('id')!r}: no canonical place for {sorted(unknown)}"
        )
    lines = ["[[recipe]]"]
    for key in RECIPE_KEYS:
        if key not in recipe:
            continue
        value = recipe[key]
        if key in MULTILINE:
            lines.append(f"{key} = [")
            lines.extend(f"  {_value(item, key)}," for item in value)
            lines.append("]")
        elif key == "pairs_with":
            missing = [target for target in value if target not in names]
            if missing:
                raise CanonicalError(
                    f"recipe {recipe.get('id')!r}: pairs with unknown {missing}"
                )
            comment = ", ".join(names[target] for target in value)
            lines.append(f"{key} = {_value(value, key)}  # {comment}")
        else:
            lines.append(f"{key} = {_value(value, key)}")
    return "\n".join(lines) + "\n"


def _value(value: Any, key: str) -> str:
    # bool before int: True is an int in Python.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CanonicalError(f"{key}: {value} has no TOML form here")
        return repr(value)
    if isinstance(value, str):
        # A JSON string is a valid TOML basic string: the same escapes, and
        # json never writes the one JSON-only escape (\/). The one character
        # JSON leaves raw and TOML forbids raw is DEL (U+007F).
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, list):
        return "[" + ", ".join(_value(item, key) for item in value) + "]"
    if isinstance(value, dict):
        order = INLINE_KEYS.get(key)
        if order is None:
            raise CanonicalError(f"{key}: no canonical key order for a table")
        unknown = set(value) - set(order)
        if unknown:
            raise CanonicalError(f"{key}: no canonical place for {sorted(unknown)}")
        items = [f"{k} = {_value(value[k], key)}" for k in order if k in value]
        return "{ " + ", ".join(items) + " }"
    raise CanonicalError(f"{key}: can't write a {type(value).__name__}")
