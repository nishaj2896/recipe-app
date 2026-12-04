"""The checked-in data files load with the startup checks (ADR-0002 rule 7)."""

import hashlib
from collections import Counter
from pathlib import Path

import pytest

from recipe_app.domain.catalog import Diet, IngredientCatalog, IngredientClass
from recipe_app.domain.names import name_problem
from recipe_app.domain.recipe import Recipe
from recipe_app.infra.data import load_catalog, load_recipe_book, load_recipes
from tests.domain.factories import DATA_DIR

DISHES_DIR = DATA_DIR.parent / "web" / "public" / "dishes"


def test_seed_file_loads(seed: tuple[Recipe, ...]) -> None:
    assert len(seed) >= 40


def test_seed_covers_every_diet(seed: tuple[Recipe, ...]) -> None:
    assert set(Counter(recipe.diet for recipe in seed)) == set(Diet)


def test_seed_has_all_staples_recipes(seed: tuple[Recipe, ...]) -> None:
    """The all-staples tier needs real cards for the demo and the gate."""
    all_staples = [
        recipe
        for recipe in seed
        if all(i.ingredient_class is IngredientClass.STAPLE for i in recipe.ingredients)
    ]

    assert len(all_staples) >= 2


def test_missing_data_directory_names_the_file(
    tmp_path: Path, real_catalog: IngredientCatalog
) -> None:
    """An install without the data files fails loudly at startup, not on a search."""
    with pytest.raises(FileNotFoundError, match=r"ingredients\.v1\.toml"):
        load_catalog(tmp_path)
    with pytest.raises(FileNotFoundError, match=r"no recipe directory"):
        load_recipes(real_catalog, tmp_path)


def test_every_photo_matches_its_recipe(real_catalog: IngredientCatalog) -> None:
    """ADR-0008 rule 4 until the photos leave the repository (ADR-0021 rule 4):
    each photo still here is its recipe's 800 px file at its version, and no
    file is orphaned. A recipe with an image but no file here is expected only
    after the switch to RECIPE_APP_MEDIA_URL (rule 11): before it, such a
    recipe would show the drawn bowl, so a photo data PR must not land early."""
    book = load_recipe_book(real_catalog, DATA_DIR)
    versions = {
        f"{recipe_id}.webp": content.image.version
        for recipe_id, content in book.content.items()
        if content.image is not None
    }
    on_disk = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        for path in DISHES_DIR.glob("*")
        if path.is_file()
    }

    assert {name: versions.get(name) for name in on_disk} == on_disk


def test_every_name_is_in_the_stored_style(seed: tuple[Recipe, ...]) -> None:
    """Names are stored the way the apps show them (ADR-0008 rule 9)."""
    problems = [problem for recipe in seed if (problem := name_problem(recipe.name))]

    assert problems == []
