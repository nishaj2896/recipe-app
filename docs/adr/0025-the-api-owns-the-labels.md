# ADR-0025: The API owns the words for the fixed lists, and each card carries its tint

- Status: Proposed (rules 1 to 3 built; rules 4 and 5 follow in the app and tint PRs)
- Date: 2026-12-06
- Deciders: product owner
- Related: ADR-0012 rule 1 (amended here: "the web app owns the labels"), ADR-0021 (photos on Cloudflare R2), stovekin-mobile ADR-0009 rule 8 (the photo glow on the Discover card), stovekin-mobile ADR-0010 (signed over-the-air updates and the minimum-version switch)

## Context

Both apps keep the words for the fixed lists in code. That covers diets, times, courses, moods, weather, cuisines, allergens and the free-from choices, in `web/src/rules/labels.ts` and an identical copy in stovekin-mobile. A cuisine or mood added to the recipe data therefore shows as a blank chip, or not at all, until both apps ship new code. For the phone app that can mean a store release on builds older than the over-the-air update system. Renaming "Grey and gloomy" needs two code changes.

The Discover card's photo glow (stovekin-mobile ADR-0009 rule 8) has the same problem. It is a bundled `tints.json` keyed by recipe id, so a recipe added after a build has no glow on that build.

Rejected:

- **Keep the labels in code and rely on over-the-air updates.** It still needs a code change per wording edit, and builds from before the update system never get it.
- **Send labels inside every search and card response.** That repeats the same words in every response and spreads them through many schemas.

## Decision

**1. One endpoint holds the words.** `GET /api/v1/labels` returns every list in display order: `diets` (label, short, hint), `times`, `courses` (label, short), `moods`, `weather` (label, pick), `cuisines`, `allergens` and `free_from` (label, hint). Each entry is `{id, label, …}`. The response is built once at startup and served with an ETag, so a repeat request is a 304. It is sent with `Cache-Control: public, max-age=300`.

**2. The source is `src/recipe_app/api/labels.toml`, checked at startup and in CI.** The API refuses to start, and the tests fail, if a course, mood, weather, cuisine or allergen in `recipe_app.domain.tags` has no label, if a label names a tag that doesn't exist, or if any id is listed twice. Words are plain text with no markup, and lengths are capped so a chip can't overflow. A wording change is a reviewed PR and an API deploy. Ids stay published and are never renamed (ADR-0012 rule 1). The ids of diets, times and free-from choices are also fixed in `labels.py`, because the apps act on them (rule 3): adding or renaming one is a code change made with the apps, and the file can't drift from it.

**3. This amends ADR-0012 rule 1.** "The web app owns the labels" becomes "the API owns the labels". The apps still own behaviour: which allergens a free-from choice stands for, how a time choice becomes request limits, and the diet-to-request mapping.

**4. Apps fall back, never break.** Each app bundles a copy of the file's contents for a first launch with no signal, keeps the last answer it fetched, and asks again on launch. A value the app doesn't know that arrives on a recipe (a new cuisine, course, mood, weather or allergen) is shown by the API's label, and hidden only when no label exists anywhere. The choice lists the app acts on (diets, times, free-from) show only the ids the app knows, with their words from the API; any other id is ignored, so the app never offers a choice it can't apply. Nothing in the apps may fail because a list grew.

**5. The glow becomes a field on the card.** Each photo's tint (`#rrggbb`, the colour stovekin-mobile ADR-0009 rule 8 computes) is stored next to the photo in the recipe data and returned as `tint` on every card that has a photo. A card with no tint gets the plain scrim, as today. The tint script moves from stovekin-mobile into the photo pipeline (`scripts/photos.py`), so a new photo gets its tint when it is published. The mobile app's bundled `tints.json` stays as the fallback for older API responses. This part ships in its own PR, after the endpoint.

## Consequences

- **Easier:** a new cuisine, mood or wording reaches both apps with an API deploy, with no app release and no over-the-air update. Both apps always show the same words.
- **Harder:** the labels have one more place to keep in step: the bundled fallback copies. Each app's CI compares its bundled copy with `labels.toml` (stovekin-mobile CI already reads recipe-app for its gluten list), so drift fails a check instead of going unnoticed. Until the web app's switch-over PR adds that check, `web/src/rules/labels.ts` remains a second copy that must be edited with `labels.toml`.
- **Cost:** one small cached request per launch, usually a 304.
