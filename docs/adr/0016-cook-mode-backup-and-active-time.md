# ADR-0016: Cook Mode, missing items, backup, active time and swaps

- Status: Accepted
- Date: 2026-12-02
- Deciders: Nisha
- Amends: ADR-0003 rule 10 (cook time gains a hands-off part), ADR-0006 rule 5 (the device data can be exported and imported), ADR-0008 rule 7 (the recipe detail and the search cards gain fields), ADR-0012 rules 5 and 7 (the mood screen gains a one-pot choice, which the cursor covers)
- Related: ADR-0002 (staples count as available), ADR-0009 (plan-ahead label), issue #55 (iPhone home-screen app starts empty), the AI features plan (1 Dec 2026, decisions D10 to D12)

## Context

The app helps a cook choose a recipe, then stops helping. Once the cook starts, the screen locks with wet hands, the amounts are at the top of a long page, and timers live in another app. Before shopping, there is no way to take the missing items out of the app. The saved recipes exist only on one device, with no copy anywhere; on iPhone the home-screen app does not even see what Safari saved (#55). And the card's time hides how the time is spent: Jollof rice shows 70 minutes, but about 30 of its 50 cook minutes are covered on low heat with nothing to do.

These are the parts of the AI features plan that need no AI. They change only the web app, the recipe data and small read-only parts of the API, so they can go ahead while Task 7 changes CI and deployment. The AI features follow in their own ADR after Task 7.

## Decision

### Cook Mode

**1. Cook Mode is a full-screen, one-step-at-a-time view of a recipe.** A "Start cooking" button on the recipe screen opens it at the servings the cook chose there. It shows one step per card in large type, with Back and Next buttons as large as the screen allows and swipe between cards. The first card, "Get ready", lists every ingredient with its scaled amount. Leaving Cook Mode returns to the recipe screen at the same servings.

**2. The screen stays on.** On entry Cook Mode requests a screen Wake Lock (`navigator.wakeLock.request("screen")`). The browser drops the lock when the tab is hidden, so Cook Mode requests it again on `visibilitychange` back to visible, and releases it on exit. Where the API is missing or the request is refused (iOS before 16.4, low battery mode), Cook Mode works the same and shows one line once: "Your phone may lock the screen while you cook." Nothing is sent to the server. On some iOS versions the request succeeds in the home-screen app without keeping the screen on (it held there only from iOS 18.4), and feature detection can't see that. Rule 8 sends iPhone users to that app, so the Cook Mode PR is tested on a real iPhone in the home-screen app.

**3. Each step shows the amounts it needs.** Steps never state amounts (ADR-0008), so the web app links them by name: a step lists, under its text, the scaled amount of every recipe ingredient whose name or other name appears in the step. It uses the matcher the voice input already uses (`web/src/pantry/spoken.ts`: longest phrase first, rough singulars), so "sweet potatoes" in a step finds Sweet potato, not Potato. The link is worked out on the device when Cook Mode opens; nothing is stored. An ingredient that no step names still appears on the Get ready card. A test lists such ingredients across all recipes; the list is information for future content fixes, not a failure. Amended 2026-12-03: where a step uses only part of an ingredient, read from the words just before its name, the step card shows that share instead of the full amount: "one of the onions" shows "1 of 2 medium" (counted units only; "another onion" counts as one), "half the rice" shows "half of 2 cups", and "the rest of the onions" or "the remaining onions" shows "2 medium in all". Step words are written for the recipe's own servings, so a count is scaled with the servings: cooked for twice as many, "one of the onions" shows "2 of 4 medium", and where it doesn't scale to a whole number it shows as a fraction ("half of 3 medium") or as "in all". A count followed within a few words by "each", "per" or "every" ("press one of the cashews into the middle of each") applies to each of something else, so the full amount shows. Any other wording shows the full amount, and the Get ready card always shows totals. The parser is `web/src/cook/stepShare.ts`; the mobile app keeps an identical copy with the same tests (stovekin-mobile `src/cook/stepShare.ts`), and a change to one is made to both.

**4. Times in step text become timers.** A step's text is scanned for durations: "5 minutes", "15 to 20 minutes", "1 hour", "1½ hours", "30 seconds", and their short forms ("10 min", "2 hrs"). Each one becomes a button, such as "Start 15 min"; a range starts at its low end and the button says so ("15 to 20 min, starts at 15"). A step can have more than one. A timer stores its end time, not a countdown, so it is right after the screen was locked or the tab was in the background. When it ends the app plays a short sound, and vibrates on Android (iOS has no `navigator.vibrate`). The alert runs from a timer in the page, and a phone suspends a page whose screen is locked. So if the screen locks (Wake Lock failed, or the cook locked it), the timer ends silently and the sound plays when the cook comes back; the time shown is still right. That is expected, not a bug, and goes with the deferred alerts below. Starting a timer is a tap, which lets the browser play sound later. Timers last while the app is open and are lost on reload; they are not saved to the device data. Alerts while the app is closed need push notifications and are deferred.

### Missing items

**5. The recipe screen can copy what's missing.** A "Copy missing items" button lists the recipe's ingredients the cook doesn't have, with amounts at the chosen servings: one per line, plain text, under the recipe's name, so it pastes into any notes or grocery app. "Missing" follows the deck: an ingredient is missing unless it is in the pantry, or it is a staple the cook hasn't marked as out (ADR-0002). Ingredients used "to taste" are listed without an amount. The button uses the phone's share sheet (`navigator.share`) where there is one and the clipboard otherwise, and confirms with "Copied" or the share sheet itself. It is hidden when nothing is missing. It works on the device alone.

### Backup

**6. The device data can be exported as a file.** "Back up" in settings writes `recipe-app-backup-YYYY-MM-DD.json`:

```json
{
  "format": "recipe-app-backup",
  "version": 1,
  "exported_at": "2026-12-02T10:00:00Z",
  "data": {
    "pantry": [], "outOfStaples": [], "saved": [], "hidden": [],
    "diet": null, "jain": false, "avoidAllergens": [], "avoidIngredients": []
  }
}
```

It holds the pantry, the saved and hidden lists and the food rules: what would hurt to lose. Hints already seen and the mood screen's last picks stay out. On phones with a share sheet that takes files, the file goes through it (so it can go to Files, Drive or a chat); elsewhere it downloads. The file never goes to our server.

**7. Import checks the file, then merges.** "Restore from backup" reads a file of at most 1 MB. It refuses, with one plain sentence and no change, a file whose `format` or `version` it doesn't know or whose fields don't have the types above. Ingredient and staple ids not in the catalog are dropped; recipe ids are kept, because a recipe the deck no longer has is simply never shown. Before anything changes, the app shows what will happen ("Adds 12 pantry items, 5 saved recipes and 2 allergies") with Restore and Cancel. Restore merges (plan decision D11):

- Pantry, out-of-stock staples, saved, hidden, allergies and avoided ingredients are combined, the device's own items first, with no duplicates.
- A recipe saved in one copy and hidden in the other ends up saved, which keeps the store's rule that an id is never in both lists. This holds even when the device hid it more recently than the backup saved it, so restoring an old backup can bring back a recipe the cook has since swiped away. That is deliberate: losing a saved recipe is the worse mistake.
- Hidden keeps its newest 200 (ADR-0006).
- The stricter diet wins, and Jain is on if either copy has it on, because a looser rule could put a dish the cook avoids in the deck.

Nothing is ever deleted by an import.

**8. The backup is the fix for #55.** On iPhone the install tip comes back (it has been hidden since PR #53). It now says to back up in Safari first, then restore in the home-screen app. A home-screen app that opens with no saved data and no pantry offers "Restore from backup" on its first screen. Issue #55 is closed by this. A transfer code through the API is deferred to accounts in v2, so v1 stays stateless.

### Active time

**9. Cook time gains a hands-off part.** A recipe may carry `hands_off_minutes`, from 0 to its `cook_minutes`: the minutes of cooking when the cook can walk away, counted only in stretches of 10 minutes or more (a covered simmer, baking, pressure cooking, slow roasting). Active time is `prep_minutes + cook_minutes - hands_off_minutes`. Total time does not change, so the sort key, the time filter and the cursor (ADR-0003, ADR-0007, ADR-0012) do not change. Waiting outside cooking (soaking, marinating) still counts nowhere and stays in `plan_ahead` (ADR-0009).

**10. Cards and the recipe screen show both times.** When `hands_off_minutes` is above 0, the card shows "Active 40 min · 70 min total" and the recipe screen adds a "Hands-off" row. Otherwise they show the total as today. One migration adds `recipes.hands_off_minutes` (NULL, or from 0 to `cook_minutes`, by CHECK). Search cards and the recipe detail gain `active_minutes` (an integer, or `null` while the recipe has no value yet). Adding fields keeps both responses in `/api/v1`.

**11. One-pot dishes can be filtered.** A recipe may carry `one_pot = true` when everything is cooked in one pot, pan or tray; bowls, boards and a blender used before cooking don't count. Search cards gain `one_pot`. The deck request (`POST /api/v1/recipes/search`) gains `one_pot: true`, which keeps only those recipes and is hashed into the cursor's `req` like the other filters (ADR-0012 rule 7), but only when true. `request_fingerprint` hashes a fixed dict with every filter's default, so adding `"one_pot": false` for every request would change every fingerprint and invalidate every live cursor on deploy. Leaving the key out when false keeps cursors issued before this change valid. The mood screen's "Fine-tune" section gains a "One pot" choice, remembered with the other mood picks.

**12. The data arrives after the code.** As with ADR-0009 rule 5, the loader, database, API and screens come first with no recipe using the fields. Data pull requests then fill `hands_off_minutes` and `one_pot` in batches of about 200 recipes, written by Claude from each recipe's steps and spot-checked by Nisha. When all recipes have `hands_off_minutes`, the loader starts requiring it.

### Swaps

**13. Common swaps are reviewed data.** `data/substitutions.v1.toml` lists swaps for about 150 common ingredients, each written for this project and reviewed like the dish list:

```toml
[[swap]]
for = "buttermilk"
per = { amount = 1, unit = "cup" }
use = [
  { id = "milk", amount = 1, unit = "cup" },
  { id = "lemon-juice", amount = 1, unit = "tbsp" },
]
note = "stir and leave for 5 minutes before using"
```

An ingredient may have several swaps, in order of preference. `note` is optional, at most 120 characters, and says what to do differently. The loader refuses a file whose ids aren't in the catalog, a swap that uses the ingredient it replaces, or a swap with nothing in `use`. The API serves the whole list at `GET /api/v1/substitutions`, from memory like `/api/v1/ingredients`, so it keeps answering when the database is down (ADR-0013 rule 10).

**14. A swap is shown only when the cook can make it and it keeps their food rules.** On the recipe screen, a missing ingredient with a swap shows "Out of buttermilk? Use 1 cup milk and 1 tbsp lemon juice". The swap is shown only if every item in `use` is in the pantry or is an available staple, and every item passes the cook's food rules, checked by the same code that checks recipes (`web/src/rules/check.ts`: diet, Jain, allergens, avoided ingredients). Amounts scale with the recipe's amount of the missing ingredient when the units match, and are shown as written otherwise. A missing ingredient with no swap that fits shows nothing. A swap is not checked against what the recipe itself uses: the pantry is a set with no quantities, so "use milk and lemon juice" may be offered when the recipe also needs the cook's only lemon. This is the deterministic part of the AI features plan's feature 2; the model is asked only when no reviewed swap fits, and that comes later in its own ADR.

## Consequences

- **Easier:** cooking from the phone without unlocking it, shopping for just what's missing, a saved cookbook that can't silently vanish, and a time that matches how tired the cook is.
- **Harder:** two more recipe fields to write and keep honest for every new recipe, and a reviewed swap list that grows with the catalog. The backup format is a public promise: a later version must still read version 1 files.
- **Not changed:** the API stays stateless and receives none of the device data. Ranking, the time filter and the cursor format stay as they are, apart from the new one-pot filter.
- **Deferred:** timer alerts while the app is closed or the screen is locked (push notifications), checking a swap against what the recipe already uses (needs pantry quantities; the AI swap feature meets the same question), reminders to back up, a transfer code for #55, model-suggested swaps, and filtering by active time.
