"""The web app's copy of the "No onion, garlic" ids matches the API's.

The recipe screen checks a recipe opened from search on the device
(web/src/rules/freeFrom.ts), so its list must be the one the deck filters
with (ADR-0012 rule 15).
"""

import re
import tomllib
from pathlib import Path
from typing import Any

from recipe_app.domain.food_rules import (
    GLUTEN_FREE_OATS_STAND_IN_FOR,
    NOT_HALAL_IDS,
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


def _catalog() -> dict[str, dict[str, Any]]:
    catalog = tomllib.loads(
        (Path(__file__).parents[1] / "data" / "ingredients.v1.toml").read_text()
    )
    return {item["id"]: item for item in catalog["ingredient"]}


def test_web_not_halal_ids_match_the_api() -> None:
    # The recipe page and search rows name what breaks Halal (ADR-0012 rule 16).
    web = _web_list("NOT_HALAL_IDS")
    assert web - NOT_HALAL_IDS == set(), "in the web app only"
    assert NOT_HALAL_IDS - web == set(), "in the API only"


# Non-veg items that need a halal source: meat, animal fats and anything made
# from meat. Fish-derived items (fish sauce, oyster sauce, furikake) need none,
# and rennet cheeses carry their own note, so a plain "non_veg minus fish"
# rule would over-reach; these categories are the precise cut.
HALAL_SOURCE_CATEGORIES = {"meat-and-poultry", "oils-and-fats", "pasta-and-noodles"}


def test_web_halal_meat_ids_are_the_catalog_meat_halal_keeps() -> None:
    known = _catalog()
    meat = {
        i
        for i, item in known.items()
        if item.get("diet") == "non_veg" and item["category"] in HALAL_SOURCE_CATEGORIES
    }
    assert _web_list("HALAL_MEAT_IDS") == (meat - NOT_HALAL_IDS) | {
        "chicken-stock",
        "beef-stock",
    }


def test_web_rennet_cheese_ids_are_catalog_dairy_halal_keeps() -> None:
    known = _catalog()
    ids = _web_list("RENNET_CHEESE_IDS")
    assert ids - known.keys() == set(), "not in the catalog"
    assert {i for i in ids if known[i]["category"] != "dairy-and-eggs"} == set()
    assert ids & NOT_HALAL_IDS == set(), "Halal hides these recipes already"


# Dairy that is not set with rennet: milks, creams, butter, eggs, the
# acid-set and whey cheeses, and hard cheese sold as vegetarian (microbial
# rennet). A new catalog cheese must land in one list or the other.
NOT_RENNET_DAIRY = {
    "butter", "buttermilk", "chhena", "condensed-milk", "cream", "cream-cheese",
    "creme-fraiche", "curd", "dairy-whitener", "duck-egg", "egg", "evaporated-milk",
    "ghee", "hung-curd", "kefir", "khoa", "malai", "mascarpone", "milk",
    "milk-powder", "paneer", "quail-egg", "ricotta", "ricotta-salata", "sour-cream",
    "vanilla-ice-cream", "vegetarian-hard-cheese", "whipping-cream",
}  # fmt: skip


def test_every_catalog_dairy_item_is_sorted_for_the_rennet_note() -> None:
    known = _catalog()
    dairy = {i for i, item in known.items() if item["category"] == "dairy-and-eggs"}
    rennet = _web_list("RENNET_CHEESE_IDS")
    assert rennet & NOT_RENNET_DAIRY == set(), "in both lists"
    assert dairy - rennet - NOT_RENNET_DAIRY == set(), "new dairy: sort it into a list"
    assert NOT_RENNET_DAIRY - dairy == set(), "not catalog dairy"
