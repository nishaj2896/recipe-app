"""The checked-in data files load with the startup checks (ADR-0002 rule 7)."""

import re
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import Diet, IngredientCatalog, IngredientClass
from recipe_app.domain.food_rules import (
    ALLIUMS,
    NOT_HALAL_IDS,
    ONION_GARLIC_IDS,
    READY_MADE_WITH_ALLIUMS,
)
from recipe_app.domain.names import name_problem
from recipe_app.domain.recipe import Recipe
from recipe_app.domain.tags import Allergen
from recipe_app.infra.data import load_catalog, load_recipes
from tests.domain.factories import DATA_DIR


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


def test_every_name_is_in_the_stored_style(seed: tuple[Recipe, ...]) -> None:
    """Names are stored the way the apps show them (ADR-0008 rule 9)."""
    problems = [problem for recipe in seed if (problem := name_problem(recipe.name))]

    assert problems == []


def test_every_recipe_in_the_jain_file_is_jain(seed: tuple[Recipe, ...]) -> None:
    """The Jain file only holds dishes the app marks Jain (ADR-0012 rule 2)."""
    raw = tomllib.loads((DATA_DIR / "recipes" / "jain.toml").read_text("utf-8"))
    ids = {row["id"] for row in raw["recipe"]}
    not_jain = [
        recipe.name for recipe in seed if str(recipe.id) in ids and not recipe.jain
    ]

    assert ids
    assert not_jain == []


# Kids' tiffin is nut-free and mild (the header of kids-tiffin.toml).
KIDS_TIFFIN_CHILLIES = frozenset(
    {
        "birds-eye-chillies",
        "chilli-flakes",
        "chilli-garlic-sauce",
        "chilli-oil",
        "doubanjiang",
        "dried-red-chillies",
        "gochugaru",
        "gochujang",
        "green-chillies",
        "harissa",
        "hot-sauce",
        "jalapeno",
        "pickled-jalapenos",
        "schezwan-sauce",
        "sriracha",
    }
)
KIDS_TIFFIN_CHILLI_POWDERS = frozenset({"kashmiri-chilli-powder", "red-chilli-powder"})


def test_every_kids_tiffin_recipe_is_nut_free_and_mild(
    real_catalog: IngredientCatalog,
) -> None:
    """No nuts, no green or dried chillies, at most 0.25 tsp chilli powder."""
    raw = tomllib.loads((DATA_DIR / "recipes" / "kids-tiffin.toml").read_text("utf-8"))
    broken = []
    for row in raw["recipe"]:
        for line in row["ingredients"]:
            item = real_catalog.by_id[line["id"]]
            if {Allergen.PEANUTS, Allergen.TREE_NUTS} & set(item.allergens):
                broken.append(f"{row['name']}: {item.id} is a nut")
            if item.id in KIDS_TIFFIN_CHILLIES:
                broken.append(f"{row['name']}: {item.id} is too hot")
            if item.id in KIDS_TIFFIN_CHILLI_POWDERS and (
                line.get("unit") != "tsp" or line.get("amount", 1) > 0.25
            ):
                broken.append(f"{row['name']}: more than 0.25 tsp {item.id}")

    assert raw["recipe"]
    assert broken == []


def test_no_jain_recipe_sprouts_its_pulses(seed_book: RecipeBook) -> None:
    """Sprouted pulses are not Jain (ADR-0012 rule 2), even when a step sprouts them."""
    sprouting = [
        recipe.name
        for recipe in seed_book.recipes
        if recipe.jain
        and any("sprout" in step.lower() for step in seed_book.content[recipe.id].steps)
    ]

    assert sprouting == []


# A step that ferments, or leaves, rests or chills something overnight. "No
# fermenting" (Neer Dosa) and "chill overnight to set" (a cooked slab such as
# Burmese Tofu, not a dough) don't count.
_FERMENTS = re.compile(
    r"(?<!no )\bferment|\b(rest|leave|chill)\b[^.]*\bovernight\b(?! to set)",
    re.IGNORECASE,
)


def test_no_jain_recipe_rests_a_dough_overnight(seed_book: RecipeBook) -> None:
    """A dough or batter fermented, or left overnight, ferments, which the
    stricter Jain rule leaves out (ADR-0012 rule 2), so its plan-ahead note
    must say "ferment"."""
    resting = [
        recipe.name
        for recipe in seed_book.recipes
        if recipe.jain
        and any(_FERMENTS.search(step) for step in seed_book.content[recipe.id].steps)
    ]

    assert resting == []


# A wait of an hour or more, as a step says it: "overnight", "for 4 hours",
# "for a day", "for 90 minutes". Times under 60 minutes don't count.
_LONG_WAIT = re.compile(
    r"\bovernight\b"
    r"|\b(?:an?|one|\d+(?:\.\d+)?)(?:\s*to\s*\d+)?\s*(?:hours?|days?)\b"
    r"|\b(?P<minutes>\d{2,4})(?:\s*to\s*\d+)?\s*minutes\b",
    re.IGNORECASE,
)
# Advice to cook early ("best made the night before, keeps 2 days") is not a
# wait the recipe needs, so it never goes in a plan-ahead note.
_MAKE_AHEAD_TIP = re.compile(
    r"\bbest made\b|\bkeeps\b|\bmake ahead\b|\bcan be made\b", re.IGNORECASE
)


def _has_long_wait(step: str) -> bool:
    return any(
        match["minutes"] is None or int(match["minutes"]) >= 60
        for match in _LONG_WAIT.finditer(step)
    )


def test_every_plan_ahead_wait_is_in_the_steps(seed_book: RecipeBook) -> None:
    """ADR-0009 rule 1: `plan_ahead` records hands-off waits of an hour or
    more that the steps include, never a make-ahead tip."""
    wrong = [
        recipe.name
        for recipe in seed_book.recipes
        if recipe.plan_ahead is not None
        and (
            _MAKE_AHEAD_TIP.search(recipe.plan_ahead.note)
            or not any(
                _has_long_wait(step) for step in seed_book.content[recipe.id].steps
            )
        )
    ]

    assert wrong == []


# Catalog ids that name an allium but aren't one (none yet). Add an id here
# only with a comment saying why, so "No onion, garlic" can't miss one.
NOT_ALLIUMS: frozenset[str] = frozenset()


def test_every_onion_or_garlic_ingredient_is_in_the_food_rule(
    real_catalog: IngredientCatalog,
) -> None:
    """ADR-0012 rule 15: a new onion or garlic ingredient joins the list."""
    looks_like = re.compile(r"onion|garlic|shallot|leek|chive|scallion|ramps?\b")
    found = {
        item.id
        for item in real_catalog.by_id.values()
        if looks_like.search(item.id) or looks_like.search(item.name.lower())
    }

    assert found - NOT_ALLIUMS == ALLIUMS


# Sauces, seasonings and fats that aren't Jain or vegetarian but have no
# onion or garlic, each with why.
READY_MADE_WITHOUT_ALLIUMS: frozenset[str] = frozenset(
    {
        "beef-tallow",  # rendered fat
        "doenjang",  # soybean and salt, aged months: why it isn't Jain
        "doubanjiang",  # broad bean, chilli and salt, aged
        "duck-fat",
        "fish-sauce",  # anchovy and salt
        "furikake",  # seaweed, sesame and bonito
        "gochujang",  # chilli, rice and soybean, aged
        "horseradish-sauce",  # horseradish, vinegar, cream or oil
        "japanese-mayonnaise",  # egg, oil and vinegar
        "lard",
        "mayonnaise",
        "mirin",  # rice wine
        "miso",  # soybean, koji and salt, aged
        "nutritional-yeast",  # yeast, which is why it isn't Jain
        "oyster-sauce",  # oyster extract, sugar and soy
        "pickled-mustard-greens",  # mustard greens fermented in brine
        "ponzu",  # citrus juice, soy and bonito
        "preserved-lemon",  # lemons cured in salt and their juice
        "sake",
        "shaoxing-wine",
        "shrimp-paste",  # fermented shrimp and salt
        "truffle-oil",  # oil with truffle aroma or pieces: a fungus
        "vegetarian-oyster-sauce",  # mushroom extract, soy and sugar
        "wasabi",  # horseradish, mustard and wasabi root
        "ya-cai",  # mustard stems preserved with salt and sugar
    }
)
READY_MADE = {"sauces-and-condiments", "spices-and-seasonings", "oils-and-fats"}


def test_every_jain_unsafe_sauce_or_seasoning_takes_a_side(
    real_catalog: IngredientCatalog,
) -> None:
    """A ready-made item that isn't Jain often hides onion or garlic, so each
    one is listed as having them or, with a reason, as not (ADR-0012 rule 15).
    Egg and non-veg items carry no Jain flag, so they are checked too."""
    unsafe = {
        item.id
        for item in real_catalog.by_id.values()
        if item.category in READY_MADE
        and (not item.jain or item.diet in {Diet.EGG, Diet.NON_VEG})
    }

    assert unsafe - ONION_GARLIC_IDS == READY_MADE_WITHOUT_ALLIUMS
    assert set(real_catalog.by_id) >= READY_MADE_WITH_ALLIUMS


def test_every_ingredient_with_the_egg_allergen_has_an_egg_diet(
    real_catalog: IngredientCatalog,
) -> None:
    """An item that contains egg can't be vegetarian or vegan, or a dish using
    it would show as egg-free and Jain (vanilla ice cream, 7 Dec 2026)."""
    wrong = {
        item.id
        for item in real_catalog.by_id.values()
        if Allergen.EGG in item.allergens and item.diet not in {Diet.EGG, Diet.NON_VEG}
    }

    assert wrong == set()


# Catalog ids that look like pork or alcohol but aren't, each with why.
HALAL_LOOKALIKES: frozenset[str] = frozenset(
    {
        "apple-cider-vinegar",  # vinegar: the alcohol is transformed
        "balsamic-vinegar",
        "hot-dog-buns",  # bread
        "red-wine-vinegar",
        "sherry-vinegar",
        "white-wine-vinegar",
    }
)


def test_every_pork_or_alcohol_ingredient_is_in_the_halal_rule(
    real_catalog: IngredientCatalog,
) -> None:
    """ADR-0012 rule 16: a new pork cut or drink joins the halal list."""
    looks_like = re.compile(
        r"\bpork|bacon|\bham\b|chorizo|pancetta|prosciutto|salami|pepperoni"
        r"|sausage|\blard\b|gelatin|wine|beer|\brum\b|brandy|vodka|whisk|\bgin\b"
        r"|sake\b|mirin|sherry|liqueur|cognac|\bcider\b|hot dog"
    )
    found = {
        item.id
        for item in real_catalog.by_id.values()
        if looks_like.search(item.id.replace("-", " "))
        or looks_like.search(item.name.lower())
    }

    # Teriyaki and ponzu don't look like it; the sauce test below catches them.
    assert found - HALAL_LOOKALIKES <= NOT_HALAL_IDS


# Non-veg items outside meat, fish, dairy, fats and pasta that Halal keeps,
# each with why. Anything else non-veg there (gelatin, fondant) is hidden.
HALAL_NON_VEG_KEPT: frozenset[str] = frozenset(
    {
        "beef-stock",  # the apps say to buy it halal
        "chicken-stock",  # the apps say to buy it halal
        "fish-sauce",  # fish
        "fish-stock",  # fish
        "furikake",  # bonito flakes
        "green-curry-paste",  # shrimp paste
        "kimchi",  # fish sauce or salted shrimp
        "massaman-curry-paste",  # shrimp paste
        "nam-prik-pao",  # dried shrimp and fish sauce
        "oyster-sauce",  # oysters
        "panang-curry-paste",  # shrimp paste
        "pesto",  # parmesan: cheese stays (rule 16)
        "shrimp-paste",  # fermented shrimp
        "thai-curry-paste",  # shrimp paste
        "worcestershire-sauce",  # anchovies
        "yellow-curry-paste",  # shrimp paste
    }
)


def test_every_other_non_veg_ingredient_is_sorted_for_halal(
    real_catalog: IngredientCatalog,
) -> None:
    """ADR-0012 rule 16: a new animal-derived item can't slip past Halal."""
    sorted_by_category = {
        "meat-and-poultry",
        "fish-and-seafood",
        "dairy-and-eggs",
        "oils-and-fats",
        "pasta-and-noodles",
    }
    unsorted = {
        item.id
        for item in real_catalog.by_id.values()
        if item.diet is Diet.NON_VEG and item.category not in sorted_by_category
    }
    assert unsorted - NOT_HALAL_IDS == HALAL_NON_VEG_KEPT


def test_every_halal_id_is_in_the_catalog(real_catalog: IngredientCatalog) -> None:
    assert real_catalog.by_id.keys() >= NOT_HALAL_IDS


# Every ready-made sauce or condiment that stays halal, with why, so a new
# one has to take a side (ADR-0012 rule 16). Grouped by reason.
HALAL_READY_MADE: frozenset[str] = frozenset(
    {
        # Vinegars: the alcohol is transformed, the common view.
        "apple-cider-vinegar",
        "balsamic-glaze",
        "balsamic-vinegar",
        "black-vinegar",
        "cane-vinegar",
        "malt-vinegar",
        "red-wine-vinegar",
        "rice-vinegar",
        "sherry-vinegar",
        "white-vinegar",
        "white-wine-vinegar",
        # Brewed or fermented: alcohol only as a trace of fermentation.
        "dark-soy-sauce",
        "doenjang",
        "doubanjiang",
        "gochujang",
        "kecap-manis",
        "kimchi",
        "miso",
        "pickled-mustard-greens",
        "preserved-lemon",  # cured in salt
        "sauerkraut",
        "soy-sauce",
        "tamari",
        "ya-cai",
        # Plant, fish, egg or dairy, with no pork, gelatin or alcohol.
        "barbecue-sauce",
        "beef-stock",  # the meat question, as for any meat
        "black-bean-sauce",
        "capers",
        "cayenne-pepper-sauce",
        "chicken-stock",  # the meat question, as for any meat
        "chilli-garlic-sauce",
        "chipotle-in-adobo",
        "choricero-pepper-paste",
        "cranberry-sauce",
        "fish-sauce",
        "fish-stock",
        "gherkins",
        "ginger-garlic-paste",
        "green-chutney",
        "green-curry-paste",
        "harissa",
        "hoisin-sauce",
        "horseradish-sauce",
        "hot-sauce",
        "japanese-mayonnaise",
        "japanese-worcestershire-sauce",  # vinegar, fruit and vegetables
        "kachampuli",  # garcinia fruit extract, boiled down
        "ketchup",
        "lime-pickle",
        "liquid-smoke",
        "mango-chutney",
        "mango-pickle",
        "massaman-curry-paste",
        "mayonnaise",
        "mint-sauce",
        "mixed-vegetable-pickle",
        "nam-prik-pao",
        "olives",
        "oyster-sauce",
        "panang-curry-paste",
        "pasta-sauce",
        "pesto",  # parmesan: cheese follows the rennet rule
        "pizza-sauce",
        "salsa",
        "schezwan-sauce",
        "shrimp-paste",
        "sriracha",
        "sweet-chilli-sauce",
        "tamarind-chutney",
        "tartar-sauce",
        "thai-curry-paste",
        "vegetable-stock",
        "vegetarian-oyster-sauce",
        "vegetarian-thai-red-curry-paste",
        "wasabi",
        "worcestershire-sauce",  # anchovy, malt vinegar
        "yellow-curry-paste",
        "yellow-mustard",
    }
)


def test_every_ready_made_sauce_takes_a_halal_side(
    real_catalog: IngredientCatalog,
) -> None:
    """A ready-made sauce can hide wine or mirin (teriyaki, ponzu), so each
    one is listed as not halal or, with a reason, as halal (ADR-0012 rule 16).
    """
    sauces = {
        item.id
        for item in real_catalog.by_id.values()
        if item.category == "sauces-and-condiments"
    }

    assert sauces - NOT_HALAL_IDS == HALAL_READY_MADE
