"""Recipes and ingredients as whole documents, and back to files (ADR-0028).

A recipe document is one `[[recipe]]` table as `tomllib` returns it. An
ingredient document gathers everything the catalog files say about one
ingredient: its `[[ingredient]]` row, its `[[nutrients]]` rows (its own and
those of its variants, such as boneless chicken for chicken) and the
`[[weight]]` rows for those ids. The database stores one version of each
document per change (rule 2), and `export_files` writes the files back from
them, in canonical form, so the two can be compared byte for byte (rule 10).
"""

import hashlib
import json
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from recipe_app.infra.canonical_toml import (
    CanonicalError,
    format_catalog_file,
    format_recipe_file,
)

# Bumped when the shape of a document changes, so old versions stay readable.
RECIPE_SCHEMA = 1
INGREDIENT_SCHEMA = 1

CATALOG_FILE = "ingredients.v1.toml"
NUTRIENTS_FILE = "nutrients.v1.toml"
WEIGHTS_FILE = "unit-weights.v1.toml"


@dataclass(frozen=True, slots=True)
class RecipeDocument:
    id: str
    file: str  # the file in data/recipes it is written to
    position: int  # its place in that file, from 0
    document: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class IngredientDocument:
    id: str
    position: int  # its place among the [[ingredient]] tables, from 0
    document: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Documents:
    recipes: Sequence[RecipeDocument]
    ingredients: Sequence[IngredientDocument]
    # The [[category]] rows; categories stay plain rows until the catalog
    # moves (ADR-0028 phase 3b).
    categories: Sequence[Mapping[str, Any]] = field(default_factory=tuple)


def digest(document: Mapping[str, Any]) -> str:
    """SHA-256 of a document in one fixed JSON spelling."""
    text = json.dumps(
        document, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_documents(data_dir: Path) -> Documents:
    """Every recipe and ingredient document in the data files."""
    recipes = [
        RecipeDocument(str(row["id"]), path.name, position, row)
        for path in sorted((data_dir / "recipes").glob("*.toml"))
        for position, row in enumerate(_read(path).get("recipe", []))
    ]
    catalog = _read(data_dir / CATALOG_FILE)
    nutrients = _read(data_dir / NUTRIENTS_FILE).get("nutrients", [])
    weights = _read(data_dir / WEIGHTS_FILE).get("weight", [])
    ingredients = catalog.get("ingredient", [])
    ids = {str(row["id"]) for row in ingredients}

    owner: dict[str, str] = {}
    for row in nutrients:
        entry, parent = str(row["id"]), row.get("variant_of")
        owner[entry] = str(parent) if parent is not None else entry
        if owner[entry] not in ids:
            raise CanonicalError(f"nutrients {entry!r} belong to no ingredient")
    for row in weights:
        entry = str(row["id"])
        if owner.setdefault(entry, entry) not in ids:
            raise CanonicalError(f"weight {entry!r} belongs to no ingredient")

    documents = []
    for position, row in enumerate(ingredients):
        ingredient_id = str(row["id"])
        document: dict[str, Any] = {"ingredient": row}
        mine = [r for r in nutrients if owner[str(r["id"])] == ingredient_id]
        if mine:
            document["nutrients"] = mine
        mine = [r for r in weights if owner[str(r["id"])] == ingredient_id]
        if mine:
            document["weights"] = mine
        documents.append(IngredientDocument(ingredient_id, position, document))
    return Documents(recipes, documents, tuple(catalog.get("category", [])))


def export_files(documents: Documents) -> dict[str, str]:
    """The data files these documents make, by path relative to `data/`."""
    names = {r.id: str(r.document["name"]) for r in documents.recipes}
    by_file: dict[str, list[RecipeDocument]] = {}
    for recipe in documents.recipes:
        by_file.setdefault(recipe.file, []).append(recipe)
    files = {
        f"recipes/{name}": format_recipe_file(
            [r.document for r in sorted(rows, key=lambda r: r.position)], names
        )
        for name, rows in sorted(by_file.items())
    }
    ingredients = sorted(documents.ingredients, key=lambda i: i.position)
    files[CATALOG_FILE] = format_catalog_file(
        CATALOG_FILE,
        {
            "category": list(documents.categories),
            "ingredient": [i.document["ingredient"] for i in ingredients],
        },
    )
    files[NUTRIENTS_FILE] = format_catalog_file(
        NUTRIENTS_FILE,
        {
            "nutrients": [
                r for i in ingredients for r in i.document.get("nutrients", [])
            ]
        },
    )
    files[WEIGHTS_FILE] = format_catalog_file(
        WEIGHTS_FILE,
        {"weight": [r for i in ingredients for r in i.document.get("weights", [])]},
    )
    return files


def _read(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))
