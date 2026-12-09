# ADR-0023: Plan my week

- Status: Accepted
- Date: 2026-12-05
- Amended: 2026-12-05 (rule 3: crumbs, toppings and biscuits are not a carb, and the everyday carb after the food rules; rule 6: the closest plate once the target's plates are used; rule 9: rice dishes, a fresh side at most twice a week, and a day no plate fits keeps only the main rules; rule 11: a plate's wait is its longest part's; rule 12: where the budget is checked)
- Amended: 2026-12-09 (rule 10: `country-chicken` counts as chicken)
- Note: the rule 9 and rule 11 additions follow the approved design (varied sides through the week, a full week even under strict food rules, day-before reminders for any part of the plate), not a new product decision.
- Deciders: product owner
- Related: ADR-0009 (plan-ahead wait), ADR-0012 (food rules, cuisines, rule 8 pairings), ADR-0016 (missing items), ADR-0018 (use-it-up boost), ADR-0019 (saved recipe cards), ADR-0020 (nutrition per serving and badges), stovekin-mobile ADR-0009 (device store)

## Context

People plan the week's food on a weekend, and today the app only helps one dinner at a time. Planning a week by hand means choosing seven dishes that fit everyone's food rules, checking each against the kitchen, writing one shopping list and remembering which dish needs soaking the night before.

The app already holds what a planner needs: food rules and free-from filters (ADR-0012), pantry matching and the use-it-up boost (ADR-0018), a "pairs well with" list on every main that names the right bread, rice or side from the same cuisine (ADR-0012 rule 8), nutrition per serving (ADR-0020), and the plan-ahead wait with a short note (ADR-0009).

The approved design (mockups in the project's design folder) has seven screens: setup, the week, the same week at a higher protein target, swap, a kitchen check of the whole week, a shopping list and day-before reminders. This ADR covers the planner and the API it needs. The phone's screens, storage and notifications get their own ADR in stovekin-mobile.

## Decision

### The request

1. **`POST /api/v1/plans/week` returns a week of dinner plates.** The body takes the same food rules as recipe search (`diet`, `jain`, `avoid_allergens`, `avoid_ingredient_ids`, `no_onion_garlic`, `excluded_staples`, `hidden_recipe_ids`) and the pantry (`ingredient_ids`, which may be empty here), plus:
   - `goal`: `high_protein`, `lighter_meals`, `balanced_carbs` or `none`;
   - `min_plate_protein_g`: `null` (any), 20, 25, 30 or 35;
   - `cuisines`: a list of cuisine ids; empty means "Surprise me";
   - `days`: the days to plan, as ISO dates in the person's own calendar, 1 to 7 of them;
   - `dinner_time`: the local wall-clock time dinner is eaten, `HH:MM`, default `19:00`;
   - `serves`: 1 to 12, used only for shopping amounts;
   - `saved_recipe_ids` (at most 500) and `use_up_ingredient_ids` (the starred pantry items);
   - `keep`: plates the person has already chosen or swapped, each `{date, main_id, side_ids}`, which the planner keeps and plans around;
   - `seed`: a whole number. The same body and seed give the same week; "Shuffle" sends the next seed.

   It is a POST because the body is large and personal (pantry, allergies), which must not appear in URLs or logs (ADR-0014). Nothing is stored: the week lives on the device.
2. **`POST /api/v1/plans/alternatives` returns three swaps for one day.** The body is the week's request plus `date`, the week as it stands and `part`: `plate`, `main` or `side`. Each alternative carries one reason, chosen in this order: it uses something already bought for the week, everything is in the kitchen, or it needs the fewest new things ("Buy 1 thing: chicken").

### A dinner is a full plate

3. **Every plate is a main plus sides from the main's own `pairs_with` list, from the same cuisine family.** A carb is a pairing whose course is `rice-breads`, or a bread under `breakfast` such as appam; a fresh side is a pairing whose course is `sides` or `salads` and not `rice-breads`. `pairs_with` may name a pick from another cuisine (ADR-0012 rule 8 asks only for a natural match), so the planner uses only pairings in the main's cuisine family. The families are a fixed table in code: Indian (north, south, east and west Indian, street food, South Asian), Chinese (Chinese, Indo-Chinese), Japanese, Korean, Thai and South-East Asian, Middle Eastern and Mediterranean, Italian, European (French, Spanish and Portuguese, European), American and British, Mexican and Latin, African and Caribbean. Pairings that break the food rules are skipped, as on the recipe screen.
   - **A plate with a carb:** the main, one carb and at most one fresh side.
   - **A complete plate:** a main that is already a whole dinner, decided by a positive test: the main is also `rice-breads` (biryani, khichdi, fried rice), or one of its own ingredients is in `rice-and-grains`, `pasta-and-noodles` or `bread-bakery-and-snacks` other than crumbs, crunchy toppings and biscuits (`breadcrumbs`, `panko`, `sev`, `boondi`, `papad` and the like, listed in code) (mac and cheese, burgers, pot pie, tacos). It comes with at most one fresh side and no carb.
   - **An Indian main that is not complete and has no carb pick left after the food rules** (Machher Jhol, Moong Dal, Dalma, or any main whose only carb picks the food rules remove) gets the region's everyday carb: plain steamed rice for East, South and West Indian and South Asian mains, phulka for North Indian and street food. When the food rules remove that one too (phulka in a gluten-free week), it gets the other. A plain Steamed Rice recipe is added to the book for this.
   - **Any other main with no carb pick that is not complete** (a roast, a stew) is served as it is, with at most one fresh side, like a complete plate.
4. **Plate nutrition is the sum of one serving of each part,** using the per-serving values and the same rules as ADR-0020, and is shown as an estimate. Plate time is the longest part's total time, since sides cook alongside the main.

### Choosing the week

5. **Hard rules first.** Only mains (course `mains`) with nutrition data (ADR-0020) that pass the food rules and are not hidden. Cuisines, when given, limit the mains. A plate below `min_plate_protein_g` is not used while any plate that meets it exists for that day.
6. **Protein target, honestly.** When no plate that fits the food rules reaches the target, or the plates that do are already used on other days, the planner uses the closest plate and marks it `short_of_target` with its protein. It never changes diet to reach a number: a vegetarian week stays vegetarian.
7. **Goal fit.** `high_protein` prefers mains with the ADR-0020 High protein badge; `lighter_meals` prefers plates of 450 kcal or less a serving whose main earns High protein or High fibre; `balanced_carbs` prefers plates under 30 g carbs a serving (ADR-0012 rule 15's threshold). Goals rank; they never hide plates. No claim beyond ADR-0020's badges is made.
8. **Score.** Each plate scores on goal fit, pantry match (the existing match score), the use-it-up boost, saved recipes, and reuse: a plate that uses an ingredient already bought for another day of the week scores higher. Weights live in one table in code with a test per weight.
9. **Variety.** Across the week: no recipe twice; the same main protein not on two days in a row; no cuisine more than three times when "Surprise me" (no limit when one cuisine is chosen); the same carb not on two days in a row, naan at most twice and rice dishes (plain or flavoured, such as jeera or lemon rice, and rice mains) at most three times; the same fresh side not on two days in a row and at most twice a week. When no plate keeps every variety rule on a day (a small set of candidates under strict food rules), that day keeps only "no recipe twice" and rule 11, rather than stay empty.
10. **Main protein** has no field of its own; it is derived from the main's ingredients, by the first match in this order: an ingredient in `fish-and-seafood` is fish; in `meat-and-poultry`, chicken when its id starts with `chicken` or is `country-chicken`, otherwise meat; an ingredient whose id is `egg`, `duck-egg` or `quail-egg` is egg (not `egg-noodles` or `egg-pasta`); paneer or chhena is paneer; an ingredient in `tofu-and-plant-proteins` is tofu and soya; an ingredient in `dals-and-pulses` is dal and pulses; otherwise other.
11. **Plan-ahead fits the calendar.** A plate's wait is the longest wait of its parts (ADR-0009), and it starts at `dinner_time` on the plate's date minus the wait. All times are local wall-clock times: the request's dates and `dinner_time` are the person's own, the answer gives the start as a local date and time without a zone, and the device schedules it in its own time zone, so the API never needs one. A plate whose wait is 8 hours or more is not put on the first planned day, and no two such waits start on the same date.
12. **Search.** The planner fills days in order with the best-scoring plate that keeps every rule, then improves the week by swapping pairs of days and plates while the total score rises, for a fixed number of rounds. It uses `seed` to break ties. There is no AI in this path. Budget: 300 ms at the 95th percentile, checked by a test over the real book in Postgres (the planner scales with the book's mains and their pairings, not with the synthetic 50,000-recipe search gate).

### The answer

13. **Each plate returns** `date`, `kind` (`with_carb` or `complete`), the main and sides as `PairCard` summaries (ADR-0019 rule 1), plate nutrition, plate time, `short_of_target` when set, and tags: `plan_ahead` (from ADR-0009, with the local date and time to start) and `reuses` (the ingredient ids it shares with an earlier day). The week returns the average plate nutrition and the shopping lines below.
14. **Shopping lines add the week up.** For each ingredient: the total amount for `serves` people, the dates it is needed, and the aisle (the ingredient's category). Amounts in units that convert (g and kg, ml and l, and units with an entry in `unit-weights.v1.toml`) are added into one line; others stay separate lines rather than guessing. Salt, water, to-taste and optional items are left out. Staples come back marked so the device shows them as assumed. The device decides what is "in your kitchen" from its pantry; the API does not.

## Consequences

- About 400 mains have no same-family carb in their pairings. Those that carry their own carb are complete plates; 79 Indian mains without one get the region's everyday carb; the rest are served as they are (rule 3).
- The repository gains `plan_candidates(rules)`, the mains and their pairings that pass the food rules, in one query; both adapters implement it and the contract tests check it.
- Shopping amounts are rounded to shop sizes ("2 bunches", "200 ml pack") on the device in the first release. Pack sizes per ingredient become a data file later if the device's rounding proves too rough.
- Vegetarian weeks above 25 g a plate lean on a small set of dishes today (fewer than 20 vegetarian mains reach 30 g on their own), so `short_of_target` will be common there until more such recipes are added.
- A week request costs one candidate query and in-memory work; it adds no table and stores nothing. Existing rate limits and body caps apply.
- Breakfast and lunch plans, a free protein slider, and pack-size data are deferred.
- The web app gets the same screens after the phone app, using the same endpoints.
