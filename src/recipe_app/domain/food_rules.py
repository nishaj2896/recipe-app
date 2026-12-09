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

# Ready-made sauces, seasonings, stocks, pickles, sausages and cured meats
# (chorizo, salami), meat fillings and plant-based mince that usually carry
# onion or garlic, though their names don't say so.
# Best-effort, like allergens: a brand can differ. A seed test makes every new
# Jain-unsafe sauce or seasoning take a side; Jain-flagged ones (pesto,
# kimchi) and other ready-made items (chorizo) are listed by hand.
READY_MADE_WITH_ALLIUMS: frozenset[str] = frozenset(
    {
        "achiote-paste",
        "barbecue-sauce",
        "beef-stock",
        "berbere",
        "black-bean-sauce",
        "cajun-seasoning",
        "cayenne-pepper-sauce",
        "chicken-stock",
        "chilli-oil",
        "chipotle-in-adobo",
        "chorizo",
        "everything-bagel-seasoning",
        "fish-masala",
        "fish-stock",
        "green-chutney",
        "green-curry-paste",
        "harissa",
        "hoisin-sauce",
        "hot-sauce",
        "instant-noodles",
        "japanese-worcestershire-sauce",
        "jerk-seasoning",
        "ketchup",
        "kimchi",
        "kitchen-king-masala",
        "lemon-pepper",
        "mango-chutney",
        "massaman-curry-paste",
        "meat-filled-pasta",
        "meat-masala",
        "mixed-vegetable-pickle",
        "morcilla",
        "nam-prik-pao",
        "panang-curry-paste",
        "pasta-sauce",
        "pepperoni",
        "pesto",
        "pizza-sauce",
        "plant-based-mince",
        "salami",
        "salsa",
        "sausages",
        "schezwan-sauce",
        "sriracha",
        "sweet-chilli-sauce",
        "taco-seasoning",
        "tandoori-masala",
        "tartar-sauce",
        "teriyaki-sauce",
        "thai-curry-paste",
        "vegetable-stock",
        "vegetarian-thai-red-curry-paste",
        "worcestershire-sauce",
        "yellow-curry-paste",
    }
)

ONION_GARLIC_IDS: frozenset[str] = ALLIUMS | READY_MADE_WITH_ALLIUMS

# The halal rule (ADR-0012 rule 16): pork and what is made from it, gelatin
# (usually from pork), animal rennet, and alcohol, cooking wines and the
# sauces made with them included. Vinegars, flavouring extracts and brewed
# sauces stay: the alcohol in them is transformed or a trace, the common
# view. Cheese stays too. Meat itself can't be checked; the apps say to use
# halal meat.
NOT_HALAL_IDS: frozenset[str] = frozenset(
    {
        "bacon",
        "beer",
        "brandy",
        "chorizo",
        "dijon-mustard",  # usually made with white wine
        "fondant",  # set with gelatin
        "gelatin",
        "guanciale",  # cured pork cheek
        "ham",
        "kirsch",  # cherry spirit
        "lard",
        "meat-filled-pasta",  # classic tortellini filling: pork, prosciutto, mortadella
        "mirin",
        "morcilla",  # pork blood sausage
        "pepperoni",
        "pork",
        "ponzu",  # made with mirin
        "pork-belly",
        "pork-liver",
        "prosciutto",
        "red-wine",
        "rennet",  # animal rennet; cheeses stay (most use microbial rennet)
        "rum",
        "sake",
        "salami",
        "sausages",
        "shaoxing-wine",
        "sprinkles",  # some are set with gelatin; check the label
        "teriyaki-sauce",  # soy sauce with mirin, sake or wine
        "vodka",
        "white-wine",
        "wholegrain-mustard",  # usually made with white wine
    }
)

# "Lighter on carbs": under this many grams of carbohydrate a serving, as the
# recipe screen shows it (ADR-0020 rule 5). A plain count, not a health claim.
LIGHTER_CARBS_BELOW_G = 30

# Gluten-free oats (ADR-0012 rule 18). Oats keep `gluten` because ordinary
# oats are milled alongside wheat. A recipe whose only gluten is oats can be
# made with oats labelled gluten-free, so the gluten-free food rule keeps it
# and the apps say to use them. Gluten-free oats in a pantry count as these.
GLUTEN_FREE_OATS_ID = "gluten-free-oats"
# Oat milk is not here on purpose: gluten-free oat milk is its own product,
# not something gluten-free oats make.
OAT_IDS: frozenset[str] = frozenset({"oat-flour", "rolled-oats", "steel-cut-oats"})
GLUTEN_FREE_OATS_STAND_IN_FOR: frozenset[str] = frozenset(
    {"rolled-oats", "steel-cut-oats"}
)
