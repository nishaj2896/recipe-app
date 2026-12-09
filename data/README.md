# Data files

Every data file is in canonical form (ADR-0028, phase 0): exactly what `uv run python scripts/format_data.py` writes, with a fixed key order, one layout and no comments. A test fails when a file isn't, so run the script after editing one by hand. Notes that used to be comments are fields now, so they survive the move to the database. These notes used to sit at the top of each file. The recipe files have their own notes in [`recipes/README.md`](recipes/README.md).

## `ingredients.v1.toml`

Every ingredient and category the app knows about (ADR-0002 rules 7 and 10).

- Ids are append-only: retire an entry, never rename or delete it (ADR-0001 rule 2).
- A new category and its first ingredient must land in the same PR, or the app won't start.
- `note` is for people editing the catalog; the app never reads it.

## `nutrients.v1.toml`

Nutrients per 100 g of each counted ingredient, as the recipes measure it (ADR-0020 rule 3).

- Values come from USDA FoodData Central, SR Legacy (April 2018), public domain (CC0). Cite as: U.S. Department of Agriculture, Agricultural Research Service. FoodData Central: SR Legacy, April 2018. fdc.nal.usda.gov.
- `fdc_id` names the record and `fdc_name` is its USDA description. A missing nutrient means USDA has no value for it and counts as 0.
- `proxy = true`: there is no USDA record for this food, so the closest one stands in, and `proxy_reason` says which and why. The two always go together.
- `variant_of`: a cut or form of a catalog ingredient (boneless chicken), which a recipe line picks with `nutrients = "<id>"` when its steps say so; other lines use the catalog id's entry.
- `iron_mg`: SR Legacy iron (nutrient 1089) per 100 g, recorded but not shown (ADR-0020 rule 9). Where the US record counts iron added by enriching flour or rice, `iron_mg` comes from the closest unenriched SR Legacy record instead, named in `iron_note`, so iron is never overstated.
- `edible`: the share of the weight that is eaten (bone-in meat), with `edible_note` saying what is left out.
- `note`: anything else about the entry, such as what a unit weighs for it.

## `unit-weights.v1.toml`

Grams for each unit a counted ingredient is written in (ADR-0020 rule 3).

- g and kg need no entry. Spoons and ml follow the ingredient's cup weight (1 cup = 240 ml, 16 tbsp, 48 tsp).
- A can of a bean mapped to dried beans weighs the dried beans it holds (about 95 g for a 400 g can).
- Cup and size weights come from USDA FoodData Central portion data where it has one, else a standard kitchen weight.
