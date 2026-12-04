# ADR-0020: Recipe nutrition per serving, computed from the main ingredients

- Status: Proposed
- Date: 2026-12-03
- Amended: 2026-12-03 (rules 2 to 8: negligible additives, edible share, dried-bean cans and boneless variants, the range check, columns on `recipes`, frying fat, minimum amounts for badges, and where the filters and the calories setting live); 2026-12-04 (rule 8: the recipe screen shows one nutrition line that opens a sheet, and the note moves behind "About these numbers"; rule 9: iron is recorded, not shown, and keeps the iron-rich file honest; later the same day, rule 9 adds the Iron-rich food rule and rule 8 turns the nutrition line into boxes, both decided by Nisha)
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

- every ingredient in `oils-and-fats` (oils, margarine, lard, shortening and the rest);
- `spices-and-seasonings` (hing, kasuri methi, garam masala) and `fresh-herbs`;
- `drinks-and-water`, which includes `beer`, `rum`, `red-wine` and `white-wine`: they add some calories to batters, sauces and desserts, and are left out as minor amounts;
- a short list of additives too small to move any number, named in the domain module: baking powder, baking soda, yeast, cream of tartar, fruit salt, vanilla and almond extract, rose, kewra and orange-blossom water, food colouring, gelatin, and shirataki noodles (next to no calories);
- every to-taste line.

Every other ingredient counts, including `ghee` and `butter` (`dairy-and-eggs`), even where a recipe uses them for tadka or frying (decided 2026-12-03). The rule lives in one domain function with its own tests, listing the excluded categories, so a category added later is a deliberate choice.

**3. Two new data files, reviewed like the catalog.**

```toml
# data/nutrients.v1.toml: per 100 g of the ingredient as the recipes measure it
[[nutrients]]
id = "toor-dal"            # catalog id
fdc_id = 172436            # USDA FoodData Central record: pigeon peas, mature seeds, raw
state = "dry"              # dry | raw | cooked | as-sold
kcal = 343
protein_g = 21.7
carbs_g = 62.8
fat_g = 1.5
fibre_g = 15               # sugar_g left out: USDA has no value, so it counts as 0
```

```toml
# data/unit-weights.v1.toml: grams for each unit an ingredient is written in
[[weight]]
id = "basmati-rice"
unit = "cup"
grams = 185
```

`g` and `kg` need no entry. Every other unit in use has one, `ml` and `l` included; spoons and millilitres follow the ingredient's cup weight (1 cup = 240 ml = 16 tbsp = 48 tsp). Values are copied from USDA FoodData Central's SR Legacy release (April 2018), the record named by `fdc_id`; a nutrient USDA has no value for is left out and counts as 0. A `proxy = true` entry is the closest record for a food USDA doesn't list (paneer is queso fresco, rohu is carp), and its comment says so.

Three more details keep weights honest. An `edible` share (0 to 1, default 1) takes off what isn't eaten, for ingredients mostly bought with bone: chicken 0.75, duck 0.6. A bean written in grams or cups is usually dried, so it maps to the dried record, and its `can` weight is the dried beans a 400 g can holds (95 g), not the drained weight. And an entry can be a `variant_of` a catalog ingredient, a cut the catalog doesn't tell apart: `chicken-breast-boneless`, `chicken-thigh-boneless` and `chicken-thigh-skin-on-boneless` are variants of `chicken`, and `rice-cooked` is a variant of `rice` for recipes that start from rice already cooked (a cup weighs 158 g cooked against 185 g raw, at about a third of the calories). A recipe line whose steps call for that cut names it, `{ id = "chicken", amount = 600, unit = "g", nutrients = "chicken-thigh-boneless" }`, and only the calculation reads it: the catalog, pantry matching and the database keep the one `chicken` id. A variant uses its own unit weights when it has them and the catalog id's otherwise, and CI fails when a line names an entry that isn't a variant of its ingredient.

**4. CI checks the data.** A test fails when a counted ingredient (or an `oils-and-fats` ingredient, for rule 6) used by any recipe has no nutrients entry, when a counted ingredient-unit pair has no weight, or when a recipe's serving is 0 kcal or over 1,500 kcal (chutneys and salads are rightly a few calories). About 20 well-known dishes are also checked against a typical range, so a raw-for-cooked or can-for-dried mistake shows up. An entry for an ingredient no recipe counts yet only prints a warning, so data can land ahead of the recipes that need it.

**5. The sync computes and stores it.** For each recipe the sync adds grams × nutrients per 100 g over the counted ingredients, divides by `serves`, rounds (kcal to the nearest 5, grams to 1 decimal under 10 and whole numbers above), and writes the values and the badges (rule 6) to columns on `recipes` (`kcal`, `protein_g`, `carbs_g`, `fat_g`, `fibre_g`, `sugar_g`, `nutrition_badges`) in the same transaction as the rest of the recipe. They are one row per recipe and are read with it, so a separate table would only add a join. All six are NULL until the first sync after the migration, and the API serves `nutrition: null` until then. No AI and no runtime cost.

**6. Badges follow food-label thresholds.** The badges follow EU Regulation 1924/2006, which the UK retains. India's FSSAI (Advertising and Claims) Regulations 2018 use the same fibre thresholds, but express protein as a share of the RDA (Schedule I: "High" at 10% of RDA per 100 kcal or 20% per 100 g), not as a share of energy, so an FSSAI protein test could give a different answer for some recipes.

| Badge | Rule (per serving) | Where it shows |
|---|---|---|
| High protein | protein gives at least 20% of the calories | swipe card, recipe screen, filter |
| Source of protein | at least 12% of the calories | recipe screen |
| High fibre | at least 3 g per 100 kcal | swipe card, recipe screen, filter |
| Source of fibre | at least 1.5 g per 100 kcal | recipe screen |

The per-100 g fibre tests are not used, because the finished weight of a dish is unknown. The swipe card shows only the "High" badges a recipe earns (none, one or both). The tests use "badge calories": the displayed calories plus every `oils-and-fats` line at its written amount (decided 2026-12-03). Leaving oil out would make protein's share of calories look higher than it is (for example 25% instead of 19% for a curry with 2 tbsp oil per serving). Badge calories are never shown. Deep-frying fat is listed at pot volume (6 cups of oil for Fried Chicken), and the food soaks up only part of it, so cooking fat above 4 tbsp a serving counts as 2 tbsp a serving (decided 2026-12-03). For oil that applies to the badge calories; for ghee, which the displayed numbers count, it applies there too, so ghee for frying gulab jamun counts what the sweets absorb. Butter is never capped: a lot of butter a serving is a sauce that is eaten, such as the hollandaise in Eggs Benedict, and no recipe deep-fries in butter. If one ever does, a marker on its line is the fix, not a wider cap. A serving also needs enough of the nutrient itself: at least 10 g protein for "High protein" and 5 g for "Source of protein", and at least 6 g fibre for "High fibre" and 3 g for "Source of fibre". Without that, a 25 kcal onion salad would pass the per-100 kcal test and be called high in fibre. Because of this, `oils-and-fats` ingredients need nutrients and unit weights too (rules 3 and 4), even though they never count in the displayed numbers.

**7. The API adds the fields.** `GET /api/v1/recipes/{id}` gains `nutrition`: `{ "kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "badges": [...] }`, or `null` when a recipe has none. Search cards gain `nutrition` with `kcal`, `protein_g`, `fibre_g` and `badges` only, for the card's summary line. Both changes only add fields, so they stay in `/api/v1`. The search request gains `high_protein` and `high_fibre` (default `false`): each keeps only recipes with that "High" badge, and a recipe with no nutrition yet has no badge. They are food rules (ADR-0012 rule 4): set once on the food rules screen, sent with every deck, and named on the deck's rules chip. They don't hide pairings, which are sides. They enter the cursor's request fingerprint only when on, so a cursor issued before them still matches.

**8. The apps show estimates, never claims.** The swipe card shows its "High" badges above the name and one summary line under it: time, calories, protein and fibre ("25 m · 385 kcal · 24 g protein · 8 g fibre"). The recipe screen shows a "Nutrition per serving" panel: protein and fibre first with % of reference intake ("% RI": protein 50 g, the EU/UK reference intake; fibre 30 g, UK guidance, in line with ICMR-NIN's about 30 g per 2,000 kcal), so the panel and the badges use the same EU/UK system, then calories, carbs, fat and sugar. *Amended 4 Dec 2026:* to keep the recipe screen calm, the page shows one line, "Per Serving · est." over "26 g protein · 6.5 g fibre · 420 kcal", and tapping it opens a sheet with the panel above and the badges. The sheet always says "Estimates, not medical advice." Its "About these numbers" button opens the note, which now says more: the numbers are estimated from the main ingredients (USDA data); cooking oil isn't counted, ghee and butter are; sugar is total sugar, natural and added; what RI means, with an example; and that it is a guide, not medical advice. The word "est." on the line keeps the estimate visible on the page itself. *Amended again 4 Dec 2026 (decided by Nisha):* the line becomes "Per Serving · est." over a box each for protein, fibre, calories (when shown), carbs, fat and sugar, and tapping them opens the same sheet. Calories are shown by default. One setting, "Show calories" on the profile (the web app's food rules screen, under "Nutrition"), hides calories everywhere: the calories tile on the panel and the kcal in the card line. Protein, fibre, carbs, fat, sugar, the badges and the filters stay; the setting hides calories only, as decided. No screen says healthy, low sugar, weight loss, diabetic-friendly or GLP-1, and no badge exists beyond rule 6. Cook Mode shows no nutrition.

**9. Iron is recorded, not shown.** *Added and decided 4 Dec 2026.* Each `nutrients` entry also carries `iron_mg`, per 100 g, from the same SR Legacy record (nutrient 1089). Where the US record counts iron added by enriching flour or rice (white flour, white rice, semolina, and the breads, pasta and pastry made from them), `iron_mg` comes from the closest unenriched SR Legacy record instead, named in a comment on the line, so the number is never overstated for unenriched flour. Iron per serving is worked out like the other nutrients over the counted ingredients (rule 2), but it isn't stored by the sync, sent by the API or shown in the apps. Its one use is `data/recipes/iron-rich.toml`: every recipe there has at least 4.2 mg of iron a serving (30% of the 14 mg reference intake, EU Regulation 1169/2011) and at least 1 mg per 100 displayed kcal, so a large portion can't pass on size alone. A seed test checks every recipe in that file, and another fails when an entry has no `iron_mg`. Showing iron would need its own decision under rule 8.

*Amended 4 Dec 2026 (decided by Nisha):* an **Iron-rich** food rule. The sync stores one more derived column, `recipes.iron_rich` (boolean, `false` with no nutrition), from the same two tests, and the search request gains `iron_rich` (strict boolean, in the cursor only when on, like rule 7). The amount of iron is still never stored, sent or shown; the app's switch reads "At least 4.2 mg a serving". Recipes outside `iron-rich.toml` can pass too, and the file's seed test still checks every entry there.

## Consequences

- **Easier:** every recipe, now and later, gets nutrition from data already in the file; a reviewer can trace each value to a USDA record.
- **Harder:** about 420 ingredients and 700 ingredient-unit pairs to map once, and raw-versus-cooked mistakes are easy to make; the CI range check and a spot-check of about 20 known dishes before launch catch the worst, including a ghee-tempered dal against the same dal tempered with oil.
- **Known limit:** a dish served in syrup counts all of the syrup it is written with, though some stays in the bowl, so Gulab Jamun and Jalebi read high on calories and sugar.
- **Risk:** calories read low for oily and fried dishes, by design, while a dish tempered with ghee or butter shows its fat (about 240 kcal for 2 tbsp) and the same dish made with oil does not. "About these numbers" on the nutrition sheet says which fats are counted.
- **Later:** a "Low sugar" badge at 5 g per 100 g or less; IFCT values for Indian ingredients if NIN grants permission.
