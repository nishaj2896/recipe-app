"""scripts/check_recipes.py: the pre-PR check for a new batch of recipes."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_recipes.py"

GOOD = """
[[recipe]]
id = "01a00000-0000-7000-8000-000000000001"
name = "Test Garlic Toast"
serves = 2
prep_minutes = 5
cook_minutes = 5
cuisine = "italian"
courses = ["breakfast"]
moods = ["savoury"]
ingredients = [
  { id = "white-bread", amount = 2, unit = "slice" },
  { id = "butter", amount = 1, unit = "tbsp" },
  { id = "garlic", amount = 1, unit = "clove" },
]
steps = [
  "Leave the butter at room temperature until soft.",
  "Heat the grill to high.",
  "Crush the garlic.",
  "Mash the garlic into the butter.",
  "Spread the butter over the white bread.",
  "Grill for 2 to 3 minutes, until golden at the edges. Serve hot.",
]
"""


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_recipes", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_clean_recipe_passes(script: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "batch.toml"
    path.write_text(GOOD)

    assert script.check([path]) == ([], [])


def test_house_style_problems_are_reported(script: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "batch.toml"
    path.write_text(
        GOOD.replace("Test Garlic Toast", "Test garlic toast")
        .replace("Heat the grill to high.", "Heat the oven to 200 °C (400 °F).")
        .replace(
            "Crush the garlic.", "Crush the garlic. Rest it. Chill it for 2 hours."
        )
    )

    errors, warnings = script.check([path])

    assert errors == [
        "batch.toml 'Test garlic toast': name 'Test garlic toast' should be "
        "written 'Test Garlic Toast'"
    ]
    assert warnings == [
        "batch.toml 'Test garlic toast': step 2 writes a temperature not as '180°C'",
        "batch.toml 'Test garlic toast': mentions '2 hours' but has no plan_ahead",
    ]


def test_loader_errors_block(script: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "batch.toml"
    path.write_text(GOOD.replace('"garlic"', '"no-such-ingredient"'))

    errors, _ = script.check([path])

    assert any("no-such-ingredient" in error for error in errors)
    assert script.main([str(path)]) == 1
