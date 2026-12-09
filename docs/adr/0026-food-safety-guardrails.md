# ADR-0026: Food-safety guardrails on every change

- Status: Proposed (rules 1 to 5 built)
- Date: 2026-12-08
- Deciders: product owner
- Related: ADR-0002 rule 6 (diet order), ADR-0012 (food rules, allergens, Jain), ADR-0020 (nutrition badges), ADR-0024 (deploys)

## Context

People choose recipes by their food rules: vegetarian, Jain, halal, no onion or garlic, and the allergens they avoid. A recipe's answers are worked out from its ingredients (ADR-0012 rule 2), so a recipe can't disagree with its own ingredient list. The catalog flags behind those answers are still typed by hand: each ingredient's diet, allergens and Jain flag in `data/ingredients.v1.toml`, and the halal and onion-and-garlic lists in `recipe_app/domain/food_rules.py`.

A single missing flag shows every recipe that uses that ingredient to people who can't eat it. Several were found only after they merged: a meat-filled pasta missing from the halal rule, sago marked Jain, fondant, and cottage cheese made with rennet. Recipe-data pull requests carry 30 to 120 recipes each, several a day, and each merge goes live on the next deploy. Nothing showed a reviewer which answers a change moved.

Rejected:

- **Review by reading the TOML diff.** A flag changed on one ingredient moves dozens of recipes that the diff never shows, and a code change to a food-rule list moves recipes without touching a data file.
- **Block every change to an answer.** Most changes make the app stricter (a recipe gains an allergen) or are new recipes. Blocking all of them trains people to approve without reading.

## Decision

**1. Every pull request gets a food-safety diff.** The `Food safety` workflow takes a snapshot of every answer, once with the base branch's code and data and once with the pull request's (`scripts/safety_diff.py snapshot`). It compares them and posts one table on the pull request and in the run summary. The answers covered are diet, allergens, Jain, halal, onion and garlic, gluten-free, nutrition badges, iron-rich and photo. The base side runs the base branch's own code, so a change to a list in `food_rules.py` is compared too. Each change is sorted into one of two directions:

- **Looser**: shown to more people with a food rule. Examples: a recipe became vegetarian, Jain, halal or gluten-free, lost an allergen, or lost onion or garlic; an ingredient did the same; or a published recipe or ingredient is gone.
- **Stricter**: shown to fewer people.

Badge, iron-rich, photo and name changes are listed for review. New recipes and ingredients are listed with their answers, folded under a summary line.

**2. A looser change needs a person's confirmation.** While any looser change is unconfirmed, the workflow's `food-safety review` job fails. A person checks each line and adds the `safety-reviewed` label. The table carries a digest of the looser lines. If a later push changes those lines, the workflow removes the label and fails again, so one confirmation never covers changes it didn't see. The job reads the label live from the pull request, never from the event that started the run, because a re-run replays the original event. On any run it removes the label when the label was added before the head was pushed (the time of the head commit's first check suite) and, since then, the looser lines changed or the check's own files are in the pull request; a run started by adding the label counts as newer. A run for an older head (a re-run after a newer push) fails without touching the label or the report. With no earlier report to compare (always so for a pull request from a fork, where the job can't comment), a label older than the push is treated as stale. One limit: the push time is the commit's first check suite anywhere, so a force-push back to an older commit can make a label given in between read as newer. Stricter changes, new recipes and badge changes never block.

The check also needs the label when a pull request changes the files that decide it: `scripts/safety_diff.py`, `.github/workflows/food-safety.yml` or the keyword exceptions in `tests/infra/test_catalog_keywords.py`. The failing check names the changed files. The comparison runs the base branch's copy of `safety_diff.py`, so a pull request can't change the rules it is judged by. Only its data and app code are snapshotted. One limit remains: GitHub runs the pull request's own copy of the workflow file. An edit to `food-safety.yml` is therefore flagged only while the edited file still flags it. Review of that file is the backstop.

Only the product owner adds the label. Automation in this repository may share that account, so the rule is a working agreement, not something GitHub can enforce. The deploy approval is the second, independent look: the deploy run shows the same diff against what is live (planned with the deploy guardrails).

**3. Catalog words that mean an allergen or meat must carry the flag.** `tests/infra/test_catalog_keywords.py` reads each ingredient's name and search terms. A whole word such as paneer, ghee, maida, groundnut, cashew, prawn or mustard means its allergen must be flagged. A meat or fish word means the diet must be non-veg. An animal allergen rules out a plant diet: dairy can't be vegan, and fish can only be non-veg. A word that misleads ("coconut milk", "peanut butter", "rice noodles", "fish masala") is listed as an exception by id, with the reason. That makes each exception a reviewed decision. The rules run in the existing test suite, so they block a merge today.

**4. A deploy puts only the newest, tested commit live, and asks it the safety questions first.** This amends ADR-0024 rule 8. The Deploy API workflow gains a `preflight` job that runs before the approval prompt:

- It stops when main has moved past the run's commit and a later commit changes a path that starts a deploy (the workflow's `on.push.paths`), so an older waiting run can't be approved by mistake: the later commit's own run deploys. When every later commit leaves those paths alone, as a docs-only merge does, no later run exists, so this run goes on; what it deploys is then identical to main's tip. `scripts/deploy-tip.sh` decides, from the compare API; it stops if the change list can't be read in full. (Amended 9 Dec 2026: the first version stopped on any later commit, so a docs-only merge right after a data merge left the data undeployed.)
- It waits for the whole CI workflow on that commit to pass (every job in `ci.yml`), not only the job the ruleset requires.
- It takes the food-safety snapshot of the commit and keeps it as a run artifact. The project's dependencies are installed only here, in a job with no cloud credentials.
- It writes the food-safety diff between the commit that is live and this one into the run summary, which is what the approver reads.

After approval the deploy job runs the same check again. The new revision starts with no traffic, under a `candidate` tag URL. Before any user reaches it, it must pass `/readyz` and the origin lock. It must then answer `scripts/safety_queries.py` correctly. The deploy job runs that script with `python3 -I` and the preflight snapshot, on the standard library alone, so no project dependency runs where the deploy token is. That script deals swipe decks and runs recipe searches for vegetarian, vegan, Jain, halal, no onion or garlic, and the main allergens, and checks every answer against the recipe data of the same commit. It also checks that every ingredient is listed. Only then does traffic move. If `api.stovekin.app` then fails through the Worker, or the run fails or is cancelled at any point after traffic moved, a separate step sends traffic back to the revision that served before. A runner lost outright runs no step, so that case still needs a person.

To ask past the origin lock, the deploy account reads the newest Worker key from `origin-auth-keys`. It holds the key in a 0600 file for one step and masks it in the log. This needs `roles/secretmanager.secretAccessor` on that one secret for `recipe-api-deploy`.

Migrations and the recipe sync still run before the rollout, against the database the serving revision reads (ADR-0024 rule 7). A data change is therefore live once the sync runs. The safety questions catch a bad revision, not bad data: rules 1 to 3 and the approval diff are the data's guard.

**5. Recipes that load but are still wrong fail the test suite.** The rules live in `src/recipe_app/domain/content_rules.py`, so the recipe admin runs the same ones on a draft (ADR-0028 rule 3), and `tests/infra/test_recipe_content_rules.py` runs each over the whole book. They add the mistakes the December 2026 accuracy audit found by hand. It runs with the existing tests, so it blocks a merge today:

- A dish named for an ingredient uses it ("Paneer ...", "Chicken ...", "Mushroom ..." and similar name words, each mapped to the catalog ids or category that satisfy it). Ids that contain the word but are a different food (chicken stock, egg noodles, coconut oil, dry mango powder and similar) don't count.
- No serving takes a spoonful of something strong (salt, chilli powder, turmeric, asafoetida, baking soda and similar), with a cap in teaspoons per serving for each.
- No serving holds more than 600 g of one solid ingredient, which catches a hundredfold typo in grams.
- More than 40 g of frying fat per serving appears only in a recipe whose steps fry.
- The minutes written in the steps fit within 1.5 times the total time plus 10 minutes. Each clause counts on its own, and a clause that waits (soak, rest, chill, set, marinate, dry completely) is left out. Wait words match as whole words only, so "chillies", "curry leaves" and "dry roast" still count as cooking.
- Every recipe that cooks raw poultry (each poultry id in the catalog) says in a step how to tell it is cooked through: no pink inside, juices that run clear or 75°C in the thickest part. "Tender" alone doesn't count.
- Every recipe serves 1 to 12.
- Every ingredient is used in a step, named by its catalog name, a search term or its id read as words, singular or plural. Part of a name doesn't count, so "turmeric powder" in a step doesn't use the red chilli powder. Water listed to taste is implied by a step that boils.

Each rule has an exception list keyed by recipe name, each with its reason, and a test fails if an exception names a recipe that no longer exists. An exception is a reviewed decision, like the keyword exceptions in rule 3. The rules are floors, not a proof that a recipe is right: comparing against published recipes stays a human audit, and an AI review of new recipes is a later decision.

**6. Out of scope here.** Alerting is ADR-0027.

## Consequences

- A data pull request that only adds recipes or tightens answers needs nothing extra. One that loosens any answer waits for the label.
- The table is built from the same loader the app runs, so it can't disagree with what users see.
- The `food-safety review` check is not yet required by the branch ruleset. Until the ruleset lists it, a failure is visible but does not block the merge button. Requiring all checks is planned separately.
- The keyword lists will need new words as the catalog grows. A missed word fails open, so the lists are a floor, not a proof.
