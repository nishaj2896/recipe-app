"""The food rules that aren't a diet, an allergen or a badge (ADR-0012 rule 15).

The ids are published ingredient ids (ADR-0001 rule 2). A test keeps this list
in step with the catalog, so a new onion or garlic ingredient can't be missed.
"""

# Every ingredient that is an onion, garlic or another allium, or a ready-made
# one named for them.
ALLIUMS: frozenset[str] = frozenset(
    {
        "chilli-garlic-sauce",
        "chives",
        "dried-chives",
        "garlic",
        "garlic-powder",
        "ginger-garlic-paste",
        "leek",
        "onion",
        "onion-powder",
        "shallot",
        "spring-garlic",
        "spring-onions",
    }
)

# Ready-made sauces, seasonings, stocks and pickles that usually carry onion
# or garlic, though their names don't say so. Best-effort, like allergens: a
# brand can differ. A seed test makes every new Jain-unsafe sauce or
# seasoning take a side; Jain-flagged ones (pesto, kimchi) are listed by hand.
READY_MADE_WITH_ALLIUMS: frozenset[str] = frozenset(
    {
        "barbecue-sauce",
        "black-bean-sauce",
        "cajun-seasoning",
        "chicken-stock",
        "chilli-oil",
        "everything-bagel-seasoning",
        "green-chutney",
        "harissa",
        "hoisin-sauce",
        "instant-noodles",
        "jerk-seasoning",
        "ketchup",
        "kimchi",
        "kitchen-king-masala",
        "lemon-pepper",
        "meat-masala",
        "pasta-sauce",
        "pesto",
        "pizza-sauce",
        "salsa",
        "schezwan-sauce",
        "sriracha",
        "sweet-chilli-sauce",
        "taco-seasoning",
        "tandoori-masala",
        "tartar-sauce",
        "teriyaki-sauce",
        "thai-curry-paste",
        "vegetable-stock",
        "worcestershire-sauce",
    }
)

ONION_GARLIC_IDS: frozenset[str] = ALLIUMS | READY_MADE_WITH_ALLIUMS

# "Lighter on carbs": under this many grams of carbohydrate a serving, as the
# recipe screen shows it (ADR-0020 rule 5). A plain count, not a health claim.
LIGHTER_CARBS_BELOW_G = 30
