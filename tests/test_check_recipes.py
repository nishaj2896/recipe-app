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


@pytest.mark.parametrize(
    "step",
    [
        "Add the rest of the water, cover and cook on low heat for 60 minutes.",
        "Add the bay leaves and salt and stir for 70 minutes over a low flame.",
        "Add the red chilli powder and stir now and then for 65 minutes.",
    ],
)
def test_words_that_only_look_like_waits_are_not_flagged(
    script: ModuleType, tmp_path: Path, step: str
) -> None:
    path = tmp_path / "batch.toml"
    path.write_text(GOOD.replace("Crush the garlic.", step))

    _, warnings = script.check([path])

    assert not [w for w in warnings if "plan_ahead" in w]


def test_a_real_rest_is_still_flagged(script: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "batch.toml"
    path.write_text(GOOD.replace("Crush the garlic.", "Rest the dough for 90 minutes."))

    _, warnings = script.check([path])

    assert warnings == [
        "batch.toml 'Test Garlic Toast': mentions 'Rest the dough for 90 minutes' "
        "but has no plan_ahead"
    ]


def test_risen_is_a_wait_and_provide_is_not(script: ModuleType, tmp_path: Path) -> None:
    risen = tmp_path / "risen.toml"
    risen.write_text(
        GOOD.replace("Crush the garlic.", "Knock it back once risen, after 90 minutes.")
    )
    provide = tmp_path / "provide.toml"
    provide.write_text(
        GOOD.replace(
            "Crush the garlic.", "The garlic will provide flavour over 90 minutes."
        )
    )

    assert any("plan_ahead" in w for w in script.check([risen])[1])
    assert not any("plan_ahead" in w for w in script.check([provide])[1])
