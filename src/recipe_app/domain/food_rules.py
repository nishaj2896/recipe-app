"""The food rules that aren't a diet, an allergen or a badge (ADR-0012 rule 15).

The ids are published ingredient ids (ADR-0001 rule 2). A test keeps this list
in step with the catalog, so a new onion or garlic ingredient can't be missed.
"""

# Every ingredient that is an onion, garlic or another allium, or a ready-made
# one named for them. Best-effort, like allergens: a stock cube or a curry paste
# can still hide some.
ONION_GARLIC_IDS: frozenset[str] = frozenset(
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

# "Lighter on carbs": under this many grams of carbohydrate a serving, as the
# recipe screen shows it (ADR-0020 rule 5). A plain count, not a health claim.
LIGHTER_CARBS_BELOW_G = 30
