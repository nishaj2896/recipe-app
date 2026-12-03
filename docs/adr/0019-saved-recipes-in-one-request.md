# ADR-0019: Saved recipes in one request

- Status: Proposed
- Date: 2026-12-02
- Deciders: Nisha
- Related: ADR-0006 rule 5 (saved ids live on the device and are never pruned), ADR-0008 (recipe detail), ADR-0012 rule 8 (pairings are checked against food rules on the device), issue #49, the Stovekin phone app's cookbook

## Context

The cookbook lists every saved recipe with its photo, name and time. Today it sends one `GET /api/v1/recipes/{id}` per saved recipe, all at once (#49). Each one is a full recipe detail (amounts, steps, pairings) and a database round trip, and the cookbook uses a few fields of it. At a few dozen saves that's fine. At hundreds, opening the cookbook fires hundreds of requests together: a browser runs about six at a time over HTTP/1.1, and a phone on mobile data pays the round trip for each. The web app and the Stovekin phone app have the same cookbook, so both pay it.

## Decision

1. **`GET /api/v1/recipes/cards?ids=…` returns many saved recipes in one request.** It answers `{"results": [...]}`, each result the same summary a pairing has (`PairCard`): id, name, total time, courses, diet, Jain flag, allergens, ingredient ids, photo and the plan-ahead wait (ADR-0009), so a list can tell a quick dish from one that soaks or chills first. That is what a cookbook row shows, plus what the device needs to warn about its food rules, as with pairings (ADR-0012 rule 8).
2. **Up to 50 ids a request,** with `ids` repeated, one per recipe. More than 50, none, or one that isn't a UUID is a 422. A cookbook with more saves asks in pages of 50, in the order it lists them. Fifty ids fit easily in a URL (about 2 KB), and one page is one database query.
3. **Results come back in the order asked.** An id with no recipe is left out, and so is a repeat. The app keeps a missing id saved and shows it as "not available right now", because a recipe can be back after the next sync (ADR-0006 rule 5, as for a 404 today).
4. **GET, cacheable for five minutes** (`Cache-Control: public, max-age=300`), like recipe search: recipes change only with a sync. It reads, so it is a GET; a POST would need its own rules for caching and retries.
5. **The recipe screen still loads the full recipe** with `GET /recipes/{id}`. Only the cookbook list changes.

## Consequences

- The web cookbook and the phone app's cookbook switch to it in their own pull requests, in pages of 50, newest first, so the top of the list loads first.
- One malformed id fails its whole page with a 422. A client sends only ids it saved, which are UUIDs, so this means a bug, not a missing recipe.
- Repeated ids count toward the 50, so a client removes repeats before it pages.
- The cookbook no longer loads each full recipe, so opening one from the list now fetches its detail then. That is one request, when the cook asks for it.
- The repository gains `summaries(ids)`, which both adapters implement and the repository contract tests check.
- `cards` is now a reserved word under `/recipes/`: no recipe id can be `cards`, which UUIDs never are.
- Offline: a cookbook can cache the last answer on the device, so it opens without the network. That is left for a later change.
