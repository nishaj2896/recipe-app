"""Catalog words that mean an allergen or meat carry the flag (ADR-0026 rule 2).

An ingredient's allergens, diet and food-rule lists are typed by hand, and a
missing flag marks every recipe that uses it safe for someone it isn't. These
tests read each ingredient's name and search terms: a word from a rule below
means the flag must be there, unless the ingredient is listed as an exception
with the reason it isn't. Adding an exception is a decision a reviewer reads,
so the reason must say why the word misleads.
"""

import re

import pytest

from recipe_app.domain.catalog import (
    Diet,
    Ingredient,
    IngredientCatalog,
    IngredientClass,
)
from recipe_app.domain.tags import Allergen

# A whole word (or phrase) from the name or a search term means the allergen.
ALLERGEN_WORDS: dict[Allergen, str] = {
    Allergen.DAIRY: (
        r"milk|cream|butter|ghee|curd|yogh?urt|dahi|paneer|cheese|khoa|khoya|mawa"
        r"|whey|lassi|buttermilk|chhena|chenna|kefir|mascarpone|ricotta|mozzarella"
        r"|parmesan|feta|halloumi|labneh|crème|creme|condensed"
    ),
    Allergen.GLUTEN: (
        r"wheat|maida|atta|sooji|suji|semolina|rava|bread|breadcrumbs?|pasta"
        r"|noodles?|spaghetti|macaroni|penne|couscous|bulgur|barley|rye|seitan"
        r"|pita|naan|bun|brioche|croissant|puff pastry|filo|phyllo|vermicelli"
        r"|seviyan|semiya|dalia|panko|malt|beer"
    ),
    Allergen.PEANUTS: r"peanuts?|groundnuts?|moongphali",
    Allergen.TREE_NUTS: (
        r"almonds?|badam|cashews?|kaju|pistachios?|pista|walnuts?|akhrot|pecans?"
        r"|hazelnuts?|macadamia|brazil nuts?|pine nuts?|chironji|praline|marzipan"
    ),
    Allergen.EGG: r"eggs?|mayonnaise|mayo|meringue|aioli",
    Allergen.SOY: r"soy|soya|tofu|tempeh|edamame|miso|tamari",
    Allergen.SESAME: r"sesame|til|tahini|gingelly",
    Allergen.FISH: (
        r"fish|salmon|tuna|cod|anchov(?:y|ies)|sardines?|mackerel|pomfret|surmai"
        r"|rohu|hilsa|bangda|basa|tilapia|bonito|katsuobushi|dashi|trout|haddock"
    ),
    Allergen.CRUSTACEANS: r"prawns?|shrimps?|crab|lobster|crayfish",
    Allergen.MOLLUSCS: (
        r"clams?|mussels?|oysters?|squid|calamari|octopus|scallops?|cuttlefish"
    ),
    Allergen.MUSTARD: r"mustard|rai|sarson|dijon",
    Allergen.CELERY: r"celery|celeriac",
}

# id -> why the word doesn't mean the allergen. Keep the reason specific.
NOT_THE_ALLERGEN: dict[Allergen, dict[str, str]] = {
    Allergen.DAIRY: {
        "almond-milk": "a plant milk",
        "cashew-milk": "a plant milk",
        "coconut-milk": "a plant milk",
        "coconut-cream": "the thick part of coconut milk, no dairy",
        "oat-milk": "a plant milk",
        "rice-milk": "a plant milk",
        "soy-milk": "a plant milk",
        "almond-butter": "ground nuts, no dairy",
        "cashew-butter": "ground nuts, no dairy",
        "coconut-butter": "ground coconut, no dairy",
        "peanut-butter": "ground peanuts, no dairy",
        "pumpkin-seed-butter": "ground seeds, no dairy",
        "sunflower-seed-butter": "ground seeds, no dairy",
        "cocoa-butter": "the fat of the cocoa bean, no dairy",
        "butter-beans": "a bean (lima bean)",
        "cream-of-tartar": "potassium bitartrate, a raising agent",
        "shortening": "hydrogenated vegetable fat; 'vegetable ghee' is not ghee",
        "chocolate-sandwich-cookies": (
            "the 'cream' filling of the usual brands is sugar and vegetable fat"
        ),
        "tofu": "'soya paneer' is a name for tofu, made of soy milk",
    },
    Allergen.GLUTEN: {
        "flat-rice-noodles": "made of rice",
        "glass-noodles": "made of mung bean or sweet potato starch",
        "rice-vermicelli": "made of rice",
        "shirataki-noodles": "made of konjac",
        "sweet-potato-noodles": "made of sweet potato starch",
        "pasta-sauce": "a tomato sauce; the pasta is its own ingredient",
        "pearl-millet-flour": "bajra 'atta' is millet flour",
        "sorghum-flour": "jowar 'atta' is sorghum flour",
        "amaranth-flour": "rajgira 'atta' is amaranth flour",
        "buckwheat-flour": "kuttu 'atta' is buckwheat flour",
        "cornmeal": "makki 'atta' is maize flour",
        "finger-millet-flour": "ragi and nachni 'atta' are finger millet flour",
        "rice-flour": "chawal ka 'atta' is rice flour",
        "water-chestnut-flour": "singhara 'atta' is water chestnut flour",
    },
    Allergen.MOLLUSCS: {
        "mushroom": "oyster mushroom is a fungus",
        "vegetarian-oyster-sauce": "made of mushrooms",
    },
    Allergen.FISH: {
        "fish-masala": "a spice blend for fish, with no fish in it",
    },
}

# A whole word that means meat, fish or seafood: the diet must be non-veg.
MEAT_WORDS = (
    r"chicken|mutton|lamb|beef|pork|goat|duck|turkey|bacon|ham|sausages?|salami"
    r"|pepperoni|chorizo|prosciutto|pancetta|gelatine?|lard|tallow|veal|venison"
    r"|keema|mince|bone|stock|broth|fish|prawns?|shrimps?|crab|squid|anchov(?:y|ies)"
)

NOT_MEAT: dict[str, str] = {
    "egg": "'chicken eggs' is a search term for hen eggs (diet egg)",
    "duck-egg": "an egg (diet egg)",
    "goat-cheese": "a cheese (vegetarian)",
    "plant-based-mince": "a meat-free mince",
    "soya-granules": "'soya keema' is a meat-free mince of soya",
    "vegetable-stock": "a vegetable stock",
    "sundakkai-vathal": "dried turkey berries, a vegetable",
    "fish-masala": "a spice blend for fish, with no fish in it",
}

ANIMAL_ALLERGENS = {
    Allergen.DAIRY: Diet.VEGETARIAN,
    Allergen.EGG: Diet.EGG,
    Allergen.FISH: Diet.NON_VEG,
    Allergen.CRUSTACEANS: Diet.NON_VEG,
    Allergen.MOLLUSCS: Diet.NON_VEG,
}


def _words(ingredient: Ingredient) -> str:
    return " ".join((ingredient.name, *ingredient.search_terms)).lower()


def _says(pattern: str, ingredient: Ingredient) -> bool:
    return re.search(rf"\b(?:{pattern})\b", _words(ingredient)) is not None


@pytest.mark.parametrize("allergen", list(ALLERGEN_WORDS))
def test_every_ingredient_named_for_an_allergen_carries_it(
    real_catalog: IngredientCatalog, allergen: Allergen
) -> None:
    excused = NOT_THE_ALLERGEN.get(allergen, {})
    missing = sorted(
        ingredient.id
        for ingredient in real_catalog.by_id.values()
        if _says(ALLERGEN_WORDS[allergen], ingredient)
        and allergen not in ingredient.allergens
        and ingredient.id not in excused
    )
    assert missing == [], (
        f"named like {allergen} but not flagged: add the allergen, or list the id "
        f"in NOT_THE_ALLERGEN with the reason"
    )


def test_every_ingredient_named_for_meat_is_non_veg(
    real_catalog: IngredientCatalog,
) -> None:
    missing = sorted(
        ingredient.id
        for ingredient in real_catalog.by_id.values()
        if _says(MEAT_WORDS, ingredient)
        and ingredient.diet is not Diet.NON_VEG
        and ingredient.id not in NOT_MEAT
    )
    assert missing == [], "named like meat or fish but not non_veg"


def test_an_animal_allergen_rules_out_a_plant_diet(
    real_catalog: IngredientCatalog,
) -> None:
    wrong = sorted(
        f"{ingredient.id} ({allergen}, {ingredient.diet})"
        for ingredient in real_catalog.by_id.values()
        for allergen, least in ANIMAL_ALLERGENS.items()
        if allergen in ingredient.allergens and not ingredient.diet.allows(least)
    )
    assert wrong == []


def test_every_exception_still_names_a_catalog_ingredient(
    real_catalog: IngredientCatalog,
) -> None:
    listed = {i for ids in NOT_THE_ALLERGEN.values() for i in ids} | set(NOT_MEAT)
    assert sorted(listed - set(real_catalog.by_id)) == []


@pytest.mark.parametrize(
    ("allergen", "words", "flagged"),
    [
        (Allergen.DAIRY, "Malai paneer", True),
        (Allergen.DAIRY, "Coconut milk", True),
        (Allergen.GLUTEN, "Whole wheat flour", True),
        (Allergen.SESAME, "Tilapia", False),
        (Allergen.MUSTARD, "Raisins", False),
    ],
)
def test_the_rules_match_whole_words_only(
    allergen: Allergen, words: str, flagged: bool
) -> None:
    probe = Ingredient(
        id="probe",
        name=words,
        ingredient_class=IngredientClass.MAIN,
        kind=None,
        diet=Diet.VEGAN,
        category="probe",
        search_terms=(),
        retired=False,
    )
    assert _says(ALLERGEN_WORDS[allergen], probe) is flagged
