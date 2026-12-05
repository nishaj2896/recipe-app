# ADR-0012: Recipe search, food rules, the mood screen and pairings

- Status: Accepted
- Date: 2026-11-12
- Amended: 2026-12-04 (rule 2: the stricter Jain rule, decided by Nisha: no yeast or yeast-leavened bread, sprouted pulses, brinjal, cauliflower or figs, and no batter fermented or pulses sprouted in a plan-ahead wait); 2026-12-04 (rule 15: the No onion, garlic and Lighter on carbs food rules, decided by Nisha); 2026-12-05 (rule 18: gluten-free oats, decided by the owner)
- Deciders: Nisha
- Amends: ADR-0002 rule 6 (Jain sits beside the diet order, not in it), ADR-0003 rules 5, 6 and 9 (new filters, mood and weather fit first in the sort key, more fields in the cursor's `req`), ADR-0006 rule 5 (the device store gains food rules and mood picks), ADR-0008 rule 7 (the recipe detail and the search cards gain fields)
- Related: ADR-0007 (Postgres ranks), ADR-0009 (plan-ahead label), the approved mockups (12 Nov 2026)

## Context

Today the app has one way in: tick what is in your pantry, then swipe a deck ranked by how much of each recipe you have. Its filter sheet offers four diets and a time limit. Nisha asked for four more things, agreed in a brainstorm and approved as mockups on 12 Nov 2026:

1. **Search** for any recipe by name, with a dropdown of matches as you type.
2. **Food rules** set once and remembered: a diet, now including Jain, and allergies. A recipe that breaks them never appears in the deck.
3. **A short mood screen** before the deck: what you are making, how long you have, and, under "Fine-tune", what you are in the mood for and how the weather is making you feel. Every part is optional, and skipping it all deals today's deck.
4. **"Pairs well with"** at the bottom of a recipe, such as phulka, butter naan, jeera rice and cucumber raita under paneer butter masala.

None of this can be computed from what a recipe knows today (name, servings, times, ingredients, steps, photo, plan-ahead). A recipe has no cuisine, course, flavour or weather, and an ingredient has no allergens. The data has to be written, like the recipes were (ADR-0008 rule 1).

## Decision

**1. Recipes gain six fields, all from fixed lists.** In a recipe file:

```toml
cuisine = "north-indian"
courses = ["mains"]
moods = ["creamy", "comforting", "savoury"]
weather = ["cosy-night-in", "want-something-warming"]
also_known_as = ["paneer makhani"]
pairs_with = ["01a188ac-05a7-7dde-b069-03b15b2dd2b3", "01a15175-3c10-76ca-bf43-23fffb096acd"]
```

- `cuisine`: exactly one id from the cuisine list in `recipe_app.domain.tags` (north-indian, south-indian, east-indian, west-indian, indo-chinese, street-food, chinese, japanese, korean, thai, southeast-asian, middle-eastern, mediterranean, italian, french, spanish-portuguese, european, american-british, mexican-latin, african-caribbean, south-asian). It labels the search dropdown and lets "Thai" find Thai dishes. `south-asian` covers dishes from India's neighbours (Sri Lanka, Nepal, Pakistan and Afghanistan), so a Sri Lankan curry is not labelled South Indian (Nisha, 13 Nov 2026).
- `courses`: 1 or 2 of `breakfast`, `snacks-starters`, `soups`, `salads`, `mains`, `rice-breads`, `sides`, `desserts`, `drinks`.
- `moods`: 1 to 3 of `spicy`, `tangy`, `sweet`, `savoury`, `creamy`, `smoky`, `fresh-herby`, `comforting`, `crispy`, `sweet-sour`, `light`, `hearty`. A tag means the flavour is what the dish is known for, not that it is present at all.
- `weather`: 0 to 3 of `cool-down`, `rainy-day-cosy`, `warming`, `just-pleasant`, `grey-gloomy`, `cosy-night-in`, `sticky-sluggish`, `breezy-evening`, `under-the-weather`. Most everyday dishes suit any weather and have none.
- `also_known_as`: 0 to 5 other names people type, such as "aloo" names, Hindi names for English dishes and other names for this one dish. An alias never names a family of dishes or a spelling of one ("quesadilla", "biriyani", "meen curry"): as an exact match it would rank one member above the rest, and the trigram match already finds spellings. 1 to 60 characters each, lower case.
- `pairs_with`: 0 to 4 recipe ids, each an existing, different recipe, hand-picked (rule 8).

Lists hold no duplicates. The ids are published like ingredient ids: never renamed or reused (ADR-0001 rule 2). The web app owns the labels ("Fresh and herby", "Rainy-day cosy").

**2. Ingredients gain allergens and a Jain flag.** In `data/ingredients.v1.toml`:

- `allergens`: 0 or more of the 14 allergens food labels use: `peanuts`, `tree-nuts`, `dairy`, `egg`, `gluten`, `soy`, `sesame`, `fish`, `crustaceans`, `molluscs`, `mustard`, `celery`, `sulphites`, `lupin`. Ready-made ingredients carry what they usually contain: soy sauce is `soy` and `gluten`, fish sauce `fish`, Worcestershire sauce `fish`, `gluten` (malt vinegar) and `sulphites`, Thai curry paste `crustaceans` (shrimp paste), wine `sulphites`, ready-made pickles (achaar) and kasundi `mustard`. Asafoetida (hing) and the masalas and pickles that contain it are not tagged `gluten`, although compounded hing is often cut with wheat flour (Nisha, 13 Nov 2026). When the usual recipe varies, the tag errs towards listing it.
- Oils and seeds carry their source: mustard oil and mustard seeds are `mustard`, sesame oil and sesame seeds `sesame`, peanut (groundnut) oil `peanuts`. Refined or cold-pressed does not change the tag. Plain "oil" means a neutral vegetable oil and has none, so its search terms never name a nut or seed oil: peanut and groundnut oil belong to `groundnut-oil`, never to `oil`.
- `jain = false` on every vegan or vegetarian ingredient a Jain kitchen leaves out: onion, garlic, potato and other roots and tubers (carrot, beetroot, radish, sweet potato, yam, fresh ginger and fresh turmeric), mushrooms and honey. Also anything made from those: starches and noodles from roots and tubers (potato, tapioca, arrowroot and kuzu starch, rice paper, sweet-potato and shirataki noodles) and ready-made sauces, blends and noodles that usually contain onion or garlic. Alcohol (beer, wine, spirits, sake, mirin and Shaoxing wine) is `jain = false` too, since a Jain diet excludes it. Dried ginger and turmeric powder stay Jain. The stricter rule many Jain households keep also applies (Nisha, 4 Dec 2026): yeast and everything leavened with it (pav, buns, naan, pizza base, breads, breadcrumbs and rusk), sprouted pulses (bean sprouts and sprouted mung beans), and brinjal, cauliflower and figs are `jain = false`. It is absent, meaning true, on everything else. Egg and non-veg ingredients need no flag, because the diet already excludes them.

A recipe's allergens are the union of its ingredients' allergens. A recipe is Jain when its diet is vegan or vegetarian, none of its ingredients has `jain = false`, and its plan-ahead note (ADR-0009) doesn't ferment a batter or sprout pulses (the words "ferment" or "sprout"). Every wait of an hour or more has a plan-ahead note, so overnight idli or dosa batter and sprouted moth beans are caught even though their ingredients are Jain. A dough or batter rested overnight ferments too (Mangalore Buns, Anarsa), so its note says "ferment" as well; a seed test fails when a Jain recipe's steps rest anything overnight. Curd does not count as fermenting (Nisha, 4 Dec 2026): setting curd (Mishti Doi) and resting a curd dough for a couple of hours (Butter Naan, Bhatura, Kulcha) stay Jain, unless the recipe uses yeast. Both are computed, never hand-labelled, like diet (ADR-0002 rule 6). Jain cannot join the diet order: a vegan dish with onion is not Jain, and a Jain dish with paneer is not vegan.

**3. The loader and CI check every new field.** On load, every recipe has a cuisine, 1 or 2 courses and 1 to 3 moods; every tag is on its list; `pairs_with` ids exist and are not the recipe itself; aliases are unique across the whole book: after normalizing and folding punctuation, no alias equals any recipe's name (its own included) or another recipe's alias, so an alias finds exactly one recipe. Every allergen is on the list. A bad file stops the app from starting, as today.

**4. Food rules are filters, and they apply to the deck only.** (Amended 5 Dec 2026 by rule 17: recipe search now sorts by the food rules, never hides by them.) The deck request, `POST /api/v1/recipes/search`, gains:

- `jain`: `false` by default. `true` deals only Jain recipes and requires `diet` to be `vegetarian` or `vegan` (else `422`). The app's "Jain" diet choice sends `diet = vegetarian` and `jain = true`.
- `avoid_allergens`: up to 14 allergen ids. A recipe with any of them never appears in the deck.
- `avoid_ingredient_ids`: up to 50 ingredient ids, for the "Something else? Search any ingredient" part of food rules (coconut, mushroom). A recipe with any of them never appears.

They run first, with `diet`, the time filters and `hidden_recipe_ids` (ADR-0003 rule 6). **Recipe search (`GET /api/v1/recipes?q=`, rule 10) and the recipe detail (`GET /api/v1/recipes/{id}`) ignore the food rules and return every recipe** (Nisha, 12 Nov). They return each recipe's allergens and Jain flag, so the dropdown and the recipe screen show what a recipe contains, and the app compares it with the rules on the device: a red tag in the dropdown ("Contains peanuts") and a note at the top of the recipe ("Contains tree nuts: this recipe uses cashews, and your food rules say you're allergic to tree nuts. It won't appear in your deck."). "Pairs well with" hides pairings that break the rules.

Allergens are best-effort. The food rules screen and every allergy note say that ready-made items can hide allergens and to check their labels.

**5. The mood screen adds filters and one nudge.** The deck request gains:

- `courses`: up to 9 course ids. A recipe must have at least one of them.
- `moods`: up to 12 mood ids. A recipe must have at least one of them ("any of", so Spicy plus Tangy deals dishes that are either).
- `weather`: up to 9 weather ids. **This never removes a recipe**; it only moves recipes that suit any of them forward (rule 6).
- `min_total_minutes`: with `max_total_minutes`, the time choice. The app sends Any (neither), 15 min (`max 15`), 30 min (`max 30`), 1 hr (`max 60`) or 1 hr+ (`min 61`). The 45-minute choice goes. The time limit moves from the deck's filter sheet to the mood screen, so it lives in one place.

**6. The sort key puts fit first.** For each recipe, `fit` = the number of requested moods it has, plus 1 if it suits any requested weather. With nothing picked, every `fit` is 0. The scored tier sorts by `(-fit, -score_int, total_minutes, recipe_id)`, so a recipe that fits more of the picked moods and weather comes before one that fits fewer, and pantry match orders recipes with the same fit. With nothing picked, the order is exactly today's. The all-staples tier sorts by `(-fit, total_minutes, recipe_id)`. `SCORING_VERSION` is bumped, and the cursor's `pos` stores the new keys. Postgres computes `fit` by counting array overlaps and still only looks up `score_int` (ADR-0007 rule 2 holds: SQL never evaluates the score formula).

Nisha chose this order on 12 Nov over "pantry first, fit breaks ties": what you picked on the mood screen leads, and pantry match comes second. A consequence: with Spicy and Tangy picked, a dish that is both and needs a bigger shop comes before a dish that is only spicy and uses everything you have. The deck's tier rule still holds, so a recipe with nothing matched never appears (ADR-0003 rule 3).

**7. The cursor covers every new field.** `req` hashes `jain`, `avoid_allergens`, `avoid_ingredient_ids`, `courses`, `moods`, `weather` and `min_total_minutes` alongside today's fields, each list sorted (ADR-0003 rule 9).

**8. Pairings are hand-picked and shipped in the recipe detail.** Rules such as "a curry gets a bread" pick odd matches (naan with a Thai curry), so pairings are written per recipe, like the steps. Mains, soups and starters get 2 to 4 where there is something natural to serve alongside, and so do rice, breads and sides, which list the dishes they go with (jeera rice: dal tadka, rajma, butter chicken, rogan josh). Picks come from the dish's own cuisine where the book has a natural match, best match first, and never repeat something the dish already makes or serves. A pick's diet may differ from the dish's: the app hides picks that break the person's food rules, so a vegetarian sees the dals under jeera rice and a meat eater sees all four. Where the book allows, a vegetarian dish keeps at least two vegetarian picks. (Amended 14 Nov 2026: the owner chose to give rice, breads and sides pairings and to allow picks of any diet.) `GET /api/v1/recipes/{id}` gains `pairs_with`: a list of small cards (`id`, `name`, `image`, `total_minutes`, `courses`, `diet`, `jain`, `allergens`, `ingredient_ids`) in the order written. (`ingredient_ids` added 14 Nov 2026, when the app was built, so a pick that uses an avoided ingredient is hidden too.) The app filters them by the food rules, so the endpoint stays one cacheable response per recipe.

**9. Responses carry what the screens need.**

- Search cards gain `cuisine`, `courses`, `moods`, `weather_fit` (true when the recipe suits a requested weather, for the "Rainy-day pick" badge), `jain` and `allergens`.
- The recipe detail gains the same plus `pairs_with` (rule 8), and `allergens` there lists which ingredient brings each one: `[{ "allergen": "tree-nuts", "ingredients": [{ "id": "cashews", "name": "Cashews" }] }]`.

Adding fields keeps both responses in `/api/v1`.

**10. Recipe search has its own endpoint.** `GET /api/v1/recipes?q=pa&limit=8` returns up to `limit` (1 to 20, default 8) recipes. `q` is 2 to 60 characters; it is lower-cased and Unicode-normalised like ingredient search (ADR-0001), and accents are dropped, so "crème brûlée" finds Creme brulee. It matches, best first:

1. the start of the recipe name ("pa" finds Paneer butter masala, Pad thai);
2. the start of any word in the name or in `also_known_as`;
3. a close spelling of the name or an alias, using Postgres `pg_trgm` similarity of at least 0.3 ("biriyani" finds Biryani), for 3 or more letters (two letters are a start, not a spelling);
4. a recipe that uses an ingredient whose name or search terms start with `q` ("paneer"), or with a word of its cuisine label that does ("thai", and "indian" for all four Indian cuisines). (Accents, the 3-letter minimum and any word of the label amended 14 Nov 2026 by the owner, after review of the API.)

A recipe that matches more than one way takes its best. Results sort by that criterion first (1 before 2 before 3 before 4), then within criterion 3 by similarity, highest first, then by name. So "chicken" lists dishes named "Chicken …" before dishes that only use chicken, and the dropdown is never just the alphabetically first matches. Each result has `id`, `name`, `cuisine`, `total_minutes`, `diet`, `jain`, `image`, `allergens` and `ingredient_ids`, so the app shows "You have 9 of 13" from the pantry on the device without sending it. The response sets `Cache-Control: public, max-age=300`. The sync stores the name and each alias as its own search key (lower-cased, punctuation folded) in `recipe_search_names`, with a trigram GIN index. One row each, not one text per recipe, because a similarity against the name and its aliases joined together would be diluted by the other names. (Amended 14 Nov 2026, when the API was built.) The index needs `CREATE EXTENSION IF NOT EXISTS pg_trgm`, which ships as its own migration ahead of the index, deployed as a separate step like every migration (ADR-0005). The role that runs migrations must be allowed to create extensions; `pg_trgm` is a trusted extension since Postgres 13, so a database owner can create it on managed Postgres without superuser. Budget on the 50,000-recipe gate seed: p95 at most 100 ms, checked by the CI latency job like the deck search (ADR-0007 rule 7).

The dropdown also shows matching ingredients ("tap to add to pantry") from the catalog the app already holds, so the pantry's search box becomes one box for both. Other screens (deck, cookbook) get a search button that opens the same box.

**11. "See all" opens a results list, not a deck.** The approved mockup's button read "See all 41 recipes as a deck". A deck is ranked by pantry match, and a search for "pa" with an empty pantry would deal almost nothing, because a recipe with nothing matched is in neither tier (ADR-0003 rule 3). The button reads "See all 41 recipes" and opens a scrolling list of the same results, 20 at a time (`offset` on the same endpoint, up to 200). Each row opens the recipe, where it can be saved. Nisha confirmed the list on 12 Nov. "See all" appears only at the bottom of the search dropdown.

**12. The device store gains a version.** ADR-0006 rule 5 holds: v1 has no accounts and the device keeps the only copy. The store adds `foodRulesSeen`, `jain`, `avoidAllergens`, `avoidIngredients` and `mood` (`courses`, `time`, `moods`, `weather`), with a version bump and a migration. `maxTotalMinutes` becomes the `time` choice: 15 and 30 keep their value, 45 and 60 become "1 hr". The food rules screen opens once on first launch (with "Skip for now") and again from a profile button on the pantry. The mood screen opens from "Cook something", remembers the last picks and shows them on the deck as one chip ("Snacks · 30 min · Spicy, Tangy · Rainy-day cosy") that opens it again.

**13. A deck that runs short says so.** When moods or courses leave fewer than 5 cards on the first deck, the deck ends with "Only 3 recipes match. Show more?", which deals again without moods, and then without courses. Food rules are never widened.

**14. Delivery order.** One pull request each, reviewed and squash-merged in order:

1. This ADR.
2. Data model: the domain lists, loader checks, a migration, the sync and the API fields, with every new field optional and no recipe using it yet (as ADR-0009 rule 5 did).
3. Content: allergens and Jain flags on all ingredients, then cuisine, courses, moods, weather and aliases on all 1,000 recipes, then pairings, in pull requests of about 200 recipes. Then a pull request makes cuisine, courses and moods required.
4. API: the new filters, the sort key, recipe search and the latency budget.
5. Web: food rules, search, the mood screen, the deck chip and the recipe screen.

**15. On/off food rules.** *Added and decided 4 Dec 2026.* The search request gains two strict booleans, each `false` by default and, like the badge filters (ADR-0020 rule 7), in the cursor's `req` only when on, so older cursors still match:

- `no_onion_garlic` leaves out every recipe with an onion, garlic or another allium, as an ingredient or an assumed staple. The ids are listed in `domain/food_rules.py`: the alliums themselves (onion, garlic, shallot, leek, spring onions, spring garlic, chives, their powders and the sauces and pastes named for them), and ready-made sauces, seasonings and stocks that usually carry them (ketchup, salsa, hoisin, green chutney, vegetable stock, taco seasoning and the like). Two seed tests keep the lists honest: one fails when the catalog gains an id or name that looks like an allium but isn't listed, the other when a sauce, seasoning or oil that isn't Jain (or is egg or non-veg, which carry no Jain flag) is neither listed nor named, with a reason, as free of them. Like allergens, it is best-effort: a brand can differ. It is separate from Jain (rule 2), which also leaves out root vegetables and more.
- `lighter_carbs` keeps only recipes under 30 g of carbohydrate a serving, as the recipe screen shows it (ADR-0020 rule 5). A recipe with no nutrition yet is left out. The app calls it "Lighter on carbs" and makes no health claim: no "low carb" (a regulated wording in some markets), and no "diabetic-friendly".

Gluten-free, dairy-free, nut-free and egg-free need nothing new here: they are `avoid_allergens` (rule 4) with `gluten`, `dairy`, `peanuts` and `tree-nuts`, or `egg`, which the apps show as "Free from" choices. A recipe's tags ("Gluten-free", "Dairy-free") come from the `allergens` it already carries. Because a gluten-free tag rests on the ingredient list alone, the recipe screen adds "No gluten in the ingredients", and names hing (asafoetida), which this catalog doesn't count as gluten but which is often cut with wheat flour (rule 4).

**16. Halal.** *Added and decided 5 Dec 2026.* The search and plan requests gain one more strict boolean, `halal`, `false` by default and in the cursor's `req` only when on, like rule 15. It leaves out every recipe with an ingredient listed in `NOT_HALAL_IDS` in `domain/food_rules.py`: pork and what is made from it (bacon, ham, chorizo, salami, pepperoni, prosciutto, sausages, lard), gelatin, which is usually from pork, and alcohol, cooking wines included (beer, wine, brandy, rum, vodka, sake, mirin, Shaoxing wine), with the ready-made sauces and mustards usually made with them (teriyaki, ponzu, Dijon and wholegrain mustard). Yellow mustard stays. Vinegars and flavouring extracts (vanilla, almond, lemon, peppermint) stay, following the common view that their alcohol is transformed or a trace; so do brewed sauces such as soy sauce and miso, where alcohol is only a trace of fermentation. Rennet itself is left out, as an animal enzyme. Cheese stays, including parmesan and other cheeses traditionally made with animal rennet, because many are now made with microbial rennet and hiding them all would over-block; the apps will add a "check the cheese label" note for strict cooks. (Decided by the owner, 5 Dec 2026.) Two seed tests keep the list honest: one fails when the catalog gains an id or name that looks like pork or alcohol but is neither listed nor named, with a reason, as a look-alike; the other when a ready-made sauce or condiment is neither listed nor named, with a reason, as halal. The rule cannot vouch for how meat was slaughtered, so the apps say "use halal meat" on meat dishes and never call a dish certified halal. Like allergens, it is best-effort: a ready-made sauce can differ by brand.

**17. Recipe search sorts by the food rules, never hides by them.** *Added and decided 5 Dec 2026.* Rule 4 holds: every recipe can be found, because a person searching "pork" may be cooking for a guest, and an empty list reads as a broken app. But a list that puts 42 pork dishes in front of a halal cook with no order is not useful either. So `GET /api/v1/recipes` takes the person's food rules as optional query parameters: `diet`, `jain` (needs `diet` vegetarian or vegan), `avoid_allergens` and `avoid_ingredient_ids` (each repeated), `no_onion_garlic` and `halal`. They are the same rules, with the same meaning, as the deck's (rules 2, 4, 15 and 16), checked by one function, `ranking.keeps_food_rules`, and its SQL twin. With any rule sent, the recipes that keep them all come first, and within each group the order of rule 10 holds. Each result gains `fits`, and the response gains `fit_total`, the count of matches that fit, so the app can draw "Doesn't fit your food rules · 12" and fold the rest without loading every page. With no rules sent, every result fits and `fit_total` equals `total`, so the order is exactly rule 10's. Sorting happens on the server because results come 20 at a time; the app can't sort pages it hasn't loaded. The rules travel in the URL of a GET the CDN may cache for 5 minutes (rule 10). That is acceptable: they identify no one, and the deck already sends the same rules. The apps fold the results that don't fit below a divider, say why each one doesn't, and offer a swap when nothing fits; that is app design, approved with mockups on 5 Dec 2026.

**18. Gluten-free oats.** *Added and decided 5 Dec 2026.* Oats keep `gluten` (rule 2): ordinary oats are milled alongside wheat, and only oats produced and labelled gluten-free are safe. A recipe whose only gluten-bearing ingredients are oats (`OAT_IDS` in `domain/food_rules.py`: rolled oats, steel-cut oats, oat flour) can be made with gluten-free oats, so `avoid_allergens` containing `gluten` keeps it; any other avoided allergen still removes it. The search card, the recipe card, the pairing card and the recipe detail gain `gluten_free_oats: bool`, true for such a recipe, so the apps can show it as gluten-free with a note to use oats labelled gluten-free, and name the oats "Gluten-free" for a person who avoids gluten. The recipe's `allergens` still list `gluten`. The catalog gains `gluten-free-oats`, which no recipe names; in a pantry it counts as rolled and steel-cut oats (`GLUTEN_FREE_OATS_STAND_IN_FOR`), not oat flour.

## Consequences

- **Easier:** a cook finds a dish by name, never sees what they are allergic to or don't eat, and narrows the deck to what they feel like in two taps without filling in a form.
- **Harder:** every new recipe needs six more fields written, and allergen tags must be kept true as ingredients are added. Allergen data is a safety feature written by hand, so a wrong tag can show someone a dish they react to. The disclaimer and the conservative tagging of ready-made items reduce this; they do not remove it.
- **Deferred:** learning from swipes, a cuisine picker, festival and occasion picks, and replacing grams with kitchen measures for ingredients not bought by weight (Nisha, 12 Nov).
