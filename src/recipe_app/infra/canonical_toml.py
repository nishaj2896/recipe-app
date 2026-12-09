"""The one way a data file is written (ADR-0028, phase 0).

Every file in `data/` (the recipe files and the three catalog files) is
exactly what this module writes for the rows it holds: a fixed key order, one
layout, no hand-written comments. Each recipe's `pairs_with` line ends in a
comment naming the recipes it points at; the writer generates it from the
recipes themselves, so it is always right. The same functions will write the
private mirror once the database is the source (ADR-0028 rule 7), so a
database export can be compared with the files byte for byte.

It works on the parsed TOML (the plain dicts `tomllib` returns), not on the
domain types, so it writes back exactly the values the file holds and nothing
the domain derives.
"""

import json
import math
import tomllib
from collections.abc import Callable, Mapping, Sequence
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
# The catalog files: each table name, and the order its keys are written in.
CATALOG_TABLES: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "ingredients.v1.toml": {
        "category": ("id", "name", "position", "retired"),
        "ingredient": (
            "id",
            "name",
            "class",
            "kind",
            "diet",
            "category",
            "image",
            "search_terms",
            "allergens",
            "jain",
            "note",
            "retired",
        ),
    },
    "nutrients.v1.toml": {
        "nutrients": (
            "id",
            "variant_of",
            "fdc_id",
            "fdc_name",
            "state",
            "kcal",
            "protein_g",
            "carbs_g",
            "fat_g",
            "fibre_g",
            "sugar_g",
            "proxy",
            "proxy_reason",
            "iron_mg",
            "iron_note",
            "edible",
            "edible_note",
            "note",
        ),
    },
    "unit-weights.v1.toml": {"weight": ("id", "unit", "grams")},
}
# Tables whose order carries no meaning are written sorted, so a database
# export needs no stored position for them. Categories, ingredients and
# recipes keep the order of the file.
SORTED_TABLES: Mapping[str, Callable[[Mapping[str, Any]], Any]] = {
    "nutrients": lambda row: str(row.get("id")),
    "weight": lambda row: (str(row.get("id")), str(row.get("unit"))),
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


def format_catalog_file(name: str, tables: Mapping[str, Any]) -> str:
    """The canonical text of the catalog file `name` holding `tables` (the
    dict `tomllib` returns): each table's rows in order, tables in the fixed
    order above."""
    layout = CATALOG_TABLES.get(name)
    if layout is None:
        raise CanonicalError(f"{name}: not a catalog file")
    unknown = set(tables) - set(layout)
    if unknown:
        raise CanonicalError(f"{name}: no canonical place for {sorted(unknown)}")
    blocks = []
    for table, keys in layout.items():
        rows = tables.get(table, [])
        if table in SORTED_TABLES:
            rows = sorted(rows, key=SORTED_TABLES[table])
        for row in rows:
            extra = set(row) - set(keys)
            if extra:
                raise CanonicalError(
                    f"{name} [[{table}]] {row.get('id')!r}: "
                    f"no canonical place for {sorted(extra)}"
                )
            lines = [f"[[{table}]]"]
            lines.extend(f"{k} = {_value(row[k], k)}" for k in keys if k in row)
            blocks.append("\n".join(lines) + "\n")
    return "\n".join(blocks)


def comparable(parsed: Mapping[str, Any]) -> str:
    """A parsed data file as JSON for comparing values: tells 1 from 1.0, and
    ignores the order of the tables that are written sorted."""
    tables = {
        table: sorted(rows, key=SORTED_TABLES[table])
        if table in SORTED_TABLES
        else rows
        for table, rows in parsed.items()
    }
    return json.dumps(tables, sort_keys=True)


def format_data_dir(data_dir: Path) -> dict[str, str]:
    """The canonical text of every data file, by path relative to `data_dir`."""
    texts = {
        f"recipes/{name}": text
        for name, text in format_recipes_dir(data_dir / "recipes").items()
    }
    for name in CATALOG_TABLES:
        raw = (data_dir / name).read_text(encoding="utf-8")
        texts[name] = format_catalog_file(name, tomllib.loads(raw))
    return texts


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
