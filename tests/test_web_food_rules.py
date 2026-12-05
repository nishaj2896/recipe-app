"""The web app's copy of the "No onion, garlic" ids matches the API's.

The recipe screen checks a recipe opened from search on the device
(web/src/rules/freeFrom.ts), so its list must be the one the deck filters
with (ADR-0012 rule 15).
"""

import re
from pathlib import Path

from recipe_app.domain.food_rules import (
    GLUTEN_FREE_OATS_STAND_IN_FOR,
    OAT_IDS,
    ONION_GARLIC_IDS,
)

FREE_FROM_TS = Path(__file__).parents[1] / "web" / "src" / "rules" / "freeFrom.ts"


def _web_onion_garlic_ids() -> set[str]:
    source = FREE_FROM_TS.read_text()
    found = re.search(
        r"export const ONION_GARLIC_IDS[^=]*= new Set\(\[(?P<body>.*?)\]\)",
        source,
        re.DOTALL,
    )
    assert found, "ONION_GARLIC_IDS not found in web/src/rules/freeFrom.ts"
    return set(re.findall(r'"([^"]+)"', found["body"]))


def test_web_onion_garlic_ids_match_the_api() -> None:
    web = _web_onion_garlic_ids()
    assert web - ONION_GARLIC_IDS == set(), "in the web app only"
    assert ONION_GARLIC_IDS - web == set(), "in the API only"


def test_web_gluten_label_check_ids_are_catalog_ingredients() -> None:
    import tomllib

    source = FREE_FROM_TS.read_text()
    found = re.search(
        r"export const GLUTEN_LABEL_CHECK_IDS[^=]*= new Set\(\[(?P<body>.*?)\]\)",
        source,
        re.DOTALL,
    )
    assert found, "GLUTEN_LABEL_CHECK_IDS not found in web/src/rules/freeFrom.ts"
    ids = set(re.findall(r'"([^"]+)"', found["body"]))
    catalog = tomllib.loads(
        (Path(__file__).parents[1] / "data" / "ingredients.v1.toml").read_text()
    )
    known = {item["id"]: item for item in catalog["ingredient"]}
    assert ids - known.keys() == set(), "not in the catalog"
    # A recipe with gluten never shows the footnote, so listing one is a mistake.
    assert {i for i in ids if "gluten" in known[i].get("allergens", [])} == set()


def _web_list(name: str) -> set[str]:
    source = FREE_FROM_TS.read_text()
    found = re.search(
        rf"export const {name}[^=]*= (?:new Set\()?\[(?P<body>.*?)\]",
        source,
        re.DOTALL,
    )
    assert found, f"{name} not found in web/src/rules/freeFrom.ts"
    return set(re.findall(r'"([^"]+)"', found["body"]))


def test_web_oat_lists_match_the_api() -> None:
    assert _web_list("OAT_IDS") == OAT_IDS
    assert _web_list("GLUTEN_FREE_OATS_STAND_IN_FOR") == GLUTEN_FREE_OATS_STAND_IN_FOR
