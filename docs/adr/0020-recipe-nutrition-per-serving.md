# ADR-0020: Recipe nutrition per serving, computed from the main ingredients

- Status: Proposed
- Date: 2026-12-03
- Deciders: Nisha
- Related: ADR-0002 (ingredient catalog and categories), ADR-0005 (sync), ADR-0008 (amounts and units; "Deferred: nutrition"), ADR-0012 (food rules and mood filters), the legal and app-store risk audit (2 Dec 2026), the Stovekin phone app's recipe screen

## Context

Cooks want to know how much protein and fibre a dish gives them, and "protein and fibre badges" is on the next-quarter roadmap. No recipe carries nutrition data today. Every recipe already lists catalog ingredients with an amount and a unit (ADR-0008), so the numbers can be worked out rather than typed in.

Four sources were weighed:

- **Computed from a per-ingredient database (chosen).** USDA FoodData Central is public domain (CC0), gives nutrients per 100 g with a record id a reviewer can check, and has portion weights for many kitchen units. A new recipe gets numbers with no extra writing, and an edited amount changes them automatically.
- **Hand-written values in each recipe.** About 1,200 recipes × 6 numbers that nobody can check, and that go stale silently when an amount changes.
- **An AI estimate per recipe.** Plausible but not traceable to a source, and stale in the same way.
- **Indian Food Composition Tables (ICMR-NIN, IFCT 2017).** Better for some Indian dals and millets, but copyrighted; commercial use needs NIN's permission. Not used for now.

Nutrition facts are low risk in the app stores; health claims are not. The audit's rule for badges applies: regulatory thresholds only, and no medical, weight-loss or GLP-1 wording.

## Decision

**1. Six nutrients, per serving.** Calories (kcal), protein, carbohydrate, fat, fibre and sugar, all in grams except calories. Salt is not computed. Values are per serving at the recipe's written `serves`; the servings stepper does not change them.

**2. Only the main ingredients count.** Never counted:

- cooking fat: every ingredient in `oils-and-fats` (oils, margarine, lard, shortening and the rest), plus `ghee` and `butter`, which the catalog files under `dairy-and-eggs` but the recipes mostly use for tadka, frying and basting (Open question 2);
- `spices-and-seasonings` (hing, kasuri methi, garam masala) and `fresh-herbs`;
- `drinks-and-water`, which includes `beer`, `rum`, `red-wine` and `white-wine`: they add some calories to batters, sauces and desserts, and are left out as minor amounts;
- every to-taste line.

Every other ingredient counts. The rule lives in one domain function with its own tests, listing the excluded categories and the two named ids, so a category or fat added later is a deliberate choice.

**3. Two new data files, reviewed like the catalog.**

```toml
# data/nutrients.v1.toml: per 100 g of the ingredient as the recipes measure it (values illustrative)
[[nutrients]]
id = "toor-dal"            # catalog id
fdc_id = 172440            # USDA FoodData Central record
state = "dry"              # dry | raw | cooked | as-sold
kcal = 343
protein_g = 21.7
carbs_g = 62.8
fat_g = 1.5
fibre_g = 15.0
sugar_g = 2.9
proxy = false              # true when the record is the closest match, not the same food
```

```toml
# data/unit-weights.v1.toml: grams for each unit an ingredient is written in
[[weight]]
id = "basmati-rice"
unit = "cup"
grams = 185
```

`g`, `kg`, `ml` and `l` need no entry (`ml` uses the ingredient's density when it has one, else 1 g per ml). Values are copied from the USDA record named by `fdc_id`. A `proxy = true` entry names the food it stands in for in a comment.

**4. CI checks the data.** A test fails when a counted ingredient used by any recipe has no nutrients entry, when a counted ingredient-unit pair has no weight, or when a recipe's serving lands outside 30 to 1,500 kcal. An entry for an ingredient no recipe counts yet only prints a warning, so data can land ahead of the recipes that need it.

**5. The sync computes and stores it.** For each recipe the sync adds grams × nutrients per 100 g over the counted ingredients, divides by `serves`, rounds (kcal to the nearest 5, grams to 1 decimal under 10 and whole numbers above), and writes the values and the badges (rule 6) to a `recipe_nutrition` table in the same transaction as the rest of the recipe. No AI and no runtime cost.

**6. Badges follow food-label thresholds.** The badges follow EU Regulation 1924/2006, which the UK retains. India's FSSAI (Advertising and Claims) Regulations 2018 use the same fibre thresholds, but express protein as a share of the RDA (Schedule I: "High" at 10% of RDA per 100 kcal or 20% per 100 g), not as a share of energy, so an FSSAI protein test could give a different answer for some recipes.

| Badge | Rule (per serving) | Where it shows |
|---|---|---|
| High protein | protein gives at least 20% of the calories | swipe card, recipe screen, filter |
| Source of protein | at least 12% of the calories | recipe screen |
| High fibre | at least 3 g per 100 kcal | swipe card, recipe screen, filter |
| Source of fibre | at least 1.5 g per 100 kcal | recipe screen |

The per-100 g fibre tests are not used, because the finished weight of a dish is unknown. The swipe card shows only the "High" badges a recipe earns (none, one or both). The calories used in these tests are decided in Open question 1.

**7. The API adds the fields.** `GET /api/v1/recipes/{id}` gains `nutrition`: `{ "kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "badges": [...] }`, or `null` when a recipe has none. Search cards gain `nutrition` with `kcal`, `protein_g`, `fibre_g` and `badges` only, for the card's summary line. Both changes only add fields, so they stay in `/api/v1`. The food rules gain `high_protein` and `high_fibre` filters (ADR-0012).

**8. The apps show estimates, never claims.** The swipe card shows its "High" badges above the name and one summary line under it: time, calories, protein and fibre ("25 min · 385 kcal · 24 g protein · 8 g fibre"). The recipe screen shows a "Nutrition per serving" panel: protein and fibre first with % of reference intake ("% RI": protein 50 g, the EU/UK reference intake; fibre 30 g, UK guidance, in line with ICMR-NIN's about 30 g per 2,000 kcal), so the panel and the badges use the same EU/UK system, then calories, carbs, fat and sugar. Under it, always: "Estimated per serving from the main ingredients (USDA). Cooking oil, ghee and butter not included. Not medical advice." Calories are shown by default. One setting, "Show calories" on the Profile screen, hides calories everywhere: the calories tile on the panel and the kcal in the card line. Protein, fibre, carbs, fat, sugar, the badges and the filters stay; the setting hides calories only, as decided. No screen says healthy, low sugar, weight loss, diabetic-friendly or GLP-1, and no badge exists beyond rule 6. Cook Mode shows no nutrition.

## Open questions

1. **Calories in the badge tests.** Displayed numbers never include oil, which makes protein's share of calories look higher than it is (for example 25% instead of 19% for a curry with 2 tbsp oil per serving). Recommended: the badge tests in rule 6 use calories that include oil and other fats at their written amounts; the displayed numbers stay oil-free.

2. **Ghee and butter.** Recommended, and written into rule 2: excluded like oil, so dishes compare fairly whichever fat they use and the footnote stays true. The cost is that butter-rich bakes and ghee-rich sweets read low, as fried dishes already do. The alternatives are to count them and say so in the footnote, or to tag each fat line as cooking fat or ingredient (about 900 lines of data work).

## Consequences

- **Easier:** every recipe, now and later, gets nutrition from data already in the file; a reviewer can trace each value to a USDA record.
- **Harder:** about 420 ingredients and 700 ingredient-unit pairs to map once, and raw-versus-cooked mistakes are easy to make; the CI range check and a spot-check of about 20 known dishes before launch catch the worst.
- **Risk:** calories read low for oily, fried, butter-rich and ghee-rich dishes, by design; the note under the numbers says so.
- **Later:** a "Low sugar" badge at 5 g per 100 g or less; IFCT values for Indian ingredients if NIN grants permission.
