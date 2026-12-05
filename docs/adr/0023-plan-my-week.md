# ADR-0023: Plan my week

- Status: Proposed
- Date: 2026-12-05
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
   - `days`: the days to plan, as ISO dates, 1 to 7 of them;
   - `serves`: 1 to 12, used only for shopping amounts;
   - `saved_recipe_ids` (at most 500) and `use_up_ingredient_ids` (the starred pantry items);
   - `keep`: plates the person has already chosen or swapped, each `{date, main_id, side_ids}`, which the planner keeps and plans around;
   - `seed`: a whole number. The same body and seed give the same week; "Shuffle" sends the next seed.

   It is a POST because the body is large and personal (pantry, allergies), which must not appear in URLs or logs (ADR-0014). Nothing is stored: the week lives on the device.
2. **`POST /api/v1/plans/alternatives` returns three swaps for one day.** The body is the week's request plus `date`, the week as it stands and `part`: `plate`, `main` or `side`. Each alternative carries one reason, chosen in this order: it uses something already bought for the week, everything is in the kitchen, or it needs the fewest new things ("Buy 1 thing: chicken").

### A dinner is a full plate

3. **Every plate is a main plus its sides from the main's own `pairs_with` list.** A plate has one carb (a pairing whose course is `rice-breads`, or a bread under `breakfast` such as appam) and at most one fresh side (course `sides` or `salads`). A main that is already a rice dish (course `rice-breads` as well as `mains`, such as biryani or khichdi) gets no carb, only a fresh side. Pairings that break the food rules are skipped, as on the recipe screen. A main with no suitable carb in its list is not planned. Because pairings never cross cuisines (ADR-0012 rule 8), a plate's sides always match its main.
4. **Plate nutrition is the sum of one serving of each part,** using the per-serving values and the same rules as ADR-0020, and is shown as an estimate. Plate time is the longest part's total time, since sides cook alongside the main.

### Choosing the week

5. **Hard rules first.** Only mains (course `mains`) that pass the food rules and are not hidden. Cuisines, when given, limit the mains. A plate below `min_plate_protein_g` is not used while any plate that meets it exists for that day.
6. **Protein target, honestly.** When no plate that fits the food rules reaches the target, the planner uses the closest plate and marks it `short_of_target` with its protein. It never changes diet to reach a number: a vegetarian week stays vegetarian.
7. **Goal fit.** `high_protein` prefers mains with the ADR-0020 High protein badge; `lighter_meals` prefers plates of about 450 kcal or less with a High protein or High fibre main; `balanced_carbs` prefers plates under 30 g carbs a serving (ADR-0012 rule 15's threshold). Goals rank; they never hide plates. No claim beyond ADR-0020's badges is made.
8. **Score.** Each plate scores on goal fit, pantry match (the existing match score), the use-it-up boost, saved recipes, and reuse: a plate that uses an ingredient already bought for another day of the week scores higher. Weights live in one table in code with a test per weight.
9. **Variety.** Across the week: no recipe twice; the same main protein (paneer, chicken, fish, egg, dal and pulses, tofu and soya, other) not on two days in a row; no cuisine more than three times when "Surprise me" (no limit when one cuisine is chosen); the same carb not on two days in a row, naan at most twice and plain rice at most three times; the same fresh side not on two days in a row.
10. **Plan-ahead fits the calendar.** A plate whose main needs a wait of 8 hours or more is not put on the first planned day, and two such waits never fall on the same evening. Waits shorter than that count back from 7 pm on the day.
11. **Search.** The planner fills days in order with the best-scoring plate that keeps every rule, then improves the week by swapping pairs of days and plates while the total score rises, for a fixed number of rounds. It uses `seed` to break ties. There is no AI in this path. Budget: 300 ms at the 95th percentile, checked by a test in the CI latency job.

### The answer

12. **Each plate returns** `date`, the main and sides as `PairCard` summaries (ADR-0019 rule 1), plate nutrition, plate time, `short_of_target` when set, and tags: `plan_ahead` (from ADR-0009, with the date and time to start) and `reuses` (the ingredient ids it shares with an earlier day). The week returns the average plate nutrition and the shopping lines below.
13. **Shopping lines add the week up.** For each ingredient: the total amount for `serves` people, the dates it is needed, and the aisle (the ingredient's category). Amounts in units that convert (g and kg, ml and l, and units with an entry in `unit-weights.v1.toml`) are added into one line; others stay separate lines rather than guessing. Salt, water, to-taste and optional items are left out. Staples come back marked so the device shows them as assumed. The device decides what is "in your kitchen" from its pantry; the API does not.

## Consequences

- The repository gains `plan_candidates(rules)`, the mains and their pairings that pass the food rules, in one query; both adapters implement it and the contract tests check it.
- Shopping amounts are rounded to shop sizes ("2 bunches", "200 ml pack") on the device in the first release. Pack sizes per ingredient become a data file later if the device's rounding proves too rough.
- Vegetarian weeks above 25 g a plate lean on a small set of dishes today (13 vegetarian mains reach 30 g on their own), so `short_of_target` will be common there until more such recipes are added.
- A week request costs one candidate query and in-memory work; it adds no table and stores nothing. Existing rate limits and body caps apply.
- Breakfast and lunch plans, a free protein slider, and pack-size data are deferred.
- The web app gets the same screens after the phone app, using the same endpoints.
