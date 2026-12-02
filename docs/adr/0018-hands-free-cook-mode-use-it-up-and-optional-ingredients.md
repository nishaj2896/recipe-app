# ADR-0018: Hands-free Cook Mode, use-it-up stars and optional ingredients

- Status: Accepted
- Date: 2026-12-02
- Deciders: Nisha
- Amends: ADR-0003 rules 2, 5, 8 and 9 (optional ingredients leave the core; a use-up count joins the sort key and the cursor), ADR-0006 rule 5 (the device store gains use-up stars and the hands-free switch), ADR-0012 rule 6 (the sort key), ADR-0016 rules 3 and 4 (step cards gain ticks; timers gain names and a repeating alarm)
- Related: ADR-0002 (ingredient classes), ADR-0016 (Cook Mode, missing items, backup), the AI features plan (decision D5: nothing the cook says or shows is stored), the combined roadmap (2 Dec 2026). ADR-0017 is kept for the AI gateway, which follows Task 7.

## Context

Cook Mode (ADR-0016) shows one step at a time with its amounts and timers, but every action is still a tap, and hands covered in oil or dough don't tap. Looking away to stir and coming back, a cook can land on the wrong step or add an ingredient twice. Several timers run at once but all sound the same and say only "Step 4".

Away from the stove, food goes off because nothing tells the deck what needs using first. The swipe card lists everything a recipe lacks the same way, so a missing garnish of coriander looks as serious as missing paneer, and a recipe the cook can make in full never says so.

These are the first four weeks of the combined roadmap. Like ADR-0016, they need no AI and keep v1 stateless: what the cook stars, says or ticks stays on the device.

## Decision

### Hands-free Cook Mode

**1. A "Hands-free" switch turns on voice.** It sits in Cook Mode's header with a microphone icon, is off by default, and is remembered on the device. Turning it on the first time shows one line: "Your browser sends what you say to Google or Apple to turn it into text. This app keeps nothing." The switch is hidden where the browser has no speech recognition; read-aloud (rule 3) still works there.

**2. Voice understands a short, fixed list of commands.** Recognition runs through the browser (`SpeechRecognition`, or `webkitSpeechRecognition` on Safari), in `en-IN` as the pantry's voice input does. Each heard phrase is matched on the device, without a model, against:

| Say | Does |
| --- | --- |
| "next", "next step", "done" | the next card |
| "back", "go back", "previous" | the card before |
| "repeat", "say again", "what was that" | reads the step again |
| "what's next" | reads the next step without turning the card |
| "ingredients", "what do I need" | reads this step's ingredients and amounts |
| "how much ginger" | reads the amount of an ingredient, found with `findSpoken` |
| "start the timer", "start the 10 minute timer" | starts the step's timer, or the one whose time was said |
| "stop the timer" | stops this step's running timer |
| "added", "got it" | ticks this step's ingredients (rule 5) |

Anything else is ignored silently: no reply, no error, because the kitchen is noisy. A command that is understood gives a short spoken or shown confirmation ("Step 5 of 7"). While voice is on, recognition restarts itself when the browser ends it (Safari stops after a pause), stops while the page is hidden or the app is speaking, so it never hears itself, and stops for good when Cook Mode closes. Nothing is recorded or sent to our server. Recognition runs with `continuous = true` to keep restarts rare. Two cases are tried on real phones before the restart loop is written: Android Chrome plays a chime on every `start()`, so a restart every few seconds of silence would ding; and on some iOS versions `webkitSpeechRecognition` exists in a home-screen app but doesn't work. If recognition fails to start or errors twice in a row, the switch turns itself off with "Voice isn't working in this browser", so "hidden where there is none" also covers "present but broken".

**3. Steps can be read aloud.** With hands-free on, each card is read when it opens, using the phone's own voice (`speechSynthesis`), which needs no network and sends nothing. A speaker button on each card reads it on demand, with hands-free on or off. The Get ready card reads "Get ready: for 4", then the ingredients.

**4. Half the screen is a button.** A tap on the right half of the card, away from any button, goes to the next card, and a tap on the left half goes back, so a knuckle or wrist is enough. A drag or scroll is never a tap. Swipes and the Back and Next buttons stay as they are.

**5. Ingredients can be ticked off.** On a step card, tapping an ingredient row (or saying "added") marks it added: it is struck through and moves below the others. The Get ready card works as a mise en place list in the same way. Ticks last while Cook Mode is open and are not saved, like timers.

**6. Timers have names and keep ringing.** A timer is named after the recipe and its step number, "Jollof rice · step 4". (Amended 2 Dec 2026: naming it after the first ingredient the step names gave labels like "curry powder" for a rice timer, so Nisha chose the step number.) The strip shows timers from every recipe, so dal and rice can run together. When one ends, the alarm beeps and the phone says its name ("Jollof rice, step 4 is done"), and repeats every 5 seconds for up to a minute, until it is dismissed or stopped. After a minute it stays on screen, silent.

### Use-it-up

**7. Pantry items can be starred to use soon.** Long-pressing a pantry chip (or a "Use soon" choice in its menu, for keyboards and screen readers) stars it, and an amber star shows on the chip. The chip toggles on tap, so a long press cancels the click that follows it (or starring would also remove the item), and the chip turns off iOS's text selection and callout (`-webkit-touch-callout: none; user-select: none`). A star may carry a day: today, tomorrow, or none ("soon"). A star whose day has passed shows "Overdue" and stays until the cook removes it or the item. Stars live in the device store (`useSoon: {id, by: "YYYY-MM-DD" | null}[]`). `by` is a calendar date on the phone's own clock, not a timestamp, so "today" said at 11 pm in India is still today and doesn't show "Overdue" early. Stars are dropped when their item leaves the pantry. They go into the backup file as `useSoon`, a new optional field in version 1, so files without it still load. A restore merges them like the rest (ADR-0016 rule 7): when both copies star the same item, the earlier day wins, and a day beats none, as the stricter rule wins elsewhere; a star whose item isn't in the merged pantry is dropped.

**8. Voice can star.** The pantry's voice input understands "use up the ginger today", "the spinach needs using by tomorrow" and "the paneer is going off": a use-up word ("use up", "use", "needs using", "going off", "finish"), the ingredients found by `findSpoken`, and an optional day ("today", "tonight", "tomorrow"). Items not yet in the pantry are added and starred. Anything that doesn't match these words is handled as today: the ingredients are added.

**9. The deck puts recipes that use starred items first.** The deck request gains `use_soon_ids`, up to 20 ids, which must also be in `ingredient_ids`; an id that isn't is refused with a 422 `invalid-request`, as `jain` without a vegetarian diet is (ADR-0012 rule 4). For each recipe, `use_soon` = how many of them its core uses, but only when the recipe is missing at most 2 core ingredients; otherwise it is 0. A cook who wants to use the spinach tonight wants something they can make tonight, not a recipe that needs a shopping trip, so a starred item never lifts a recipe that is far from makeable (Nisha, 2 Dec 2026). The scored tier sorts by `(-fit, -use_soon, -score_int, total_minutes, recipe_id)`: mood and weather fit still come first (ADR-0012 rule 6), then recipes that use more starred items, then pantry match. With nothing starred, every `use_soon` is 0 and the order is exactly today's. The all-staples tier is unchanged, because a staple can't be starred. Postgres computes `use_soon` as an array overlap, like `fit`; it still never evaluates the score formula (ADR-0007). The limit is a named constant, `USE_SOON_MAX_MISSING = 2`, and the Task 3 property tests check both sides of it. Search cards gain `use_soon_ingredients` (`{id, name}`), and the card shows "Uses your spinach" in amber.

**10. The cursor covers it, without breaking live cursors twice.** `req` hashes `use_soon_ids`, sorted, only when the list is not empty, as with `one_pot` (ADR-0016 rule 11). `pos` stores the new key, so `SCORING_VERSION` goes up by one. Cursors issued before the deploy then return `cursor-expired` once and the app quietly reloads page 1 (ADR-0003 rule 9). The bump belongs to the use-it-up API pull request (rule 14, item 6). Rule 11 needs no bump of its own: its code marks no recipe optional, so no score changes, and the data pull requests that do mark them change the catalog's `content_hash`, which already expires cursors (ADR-0003 rule 9).

### Missing items on the card

**11. A recipe ingredient may be optional.** In a recipe file, `{ id = "coriander", amount = 0.25, unit = "bunch", optional = true }`. An ingredient is optional when the dish is clearly the same without it: a garnish, a finishing drizzle, a squeeze of lemon to serve. An optional ingredient is not part of the core (ADR-0003 rule 2): it is never matched, never missing and never weighed in the score. The loader refuses a recipe in which every ingredient that is not a staple is optional, so a dish can never lose its main ingredient by mistake. Search cards gain `optional_ingredients` and the recipe detail marks each ingredient `optional: true | false`.

**12. The card says what's missing plainly.** When nothing is missing, the card says "You have everything" in place of the missing line. Otherwise it says "Missing cream" as today, followed by "Optional: coriander" in quieter type when the recipe has optional ingredients the cook doesn't have. The recipe screen and Cook Mode show "optional" beside those ingredients. "Copy missing items" (ADR-0016 rule 5) lists optional ones after the rest, marked "(optional)".

**13. The data follows the code.** As in ADR-0016 rule 12: the loader, scoring, API and screens come first with no recipe marked optional. Data pull requests then mark optional ingredients in batches of about 200 recipes, written by Claude from each recipe and spot-checked by Nisha.

### Delivery order

**14. One pull request each, in order:**

1. This ADR.
2. Backup and restore, closing #55 (ADR-0016 rules 6 to 8), with the `useSoon` field reserved.
3. Cook Mode: tap halves, ingredient ticks, read-aloud, named timers and the repeating alarm (rules 3 to 6).
4. Cook Mode: hands-free voice commands (rules 1 and 2).
5. Optional ingredients and the card lines: loader, scoring, API, card and "Copy missing items" (rules 11 and 12, ADR-0016 rule 5).
6. Use-it-up: device store, pantry stars and voice (rules 7 and 8), then the API sort key and card tag (rules 9 and 10).
7. Data: optional ingredients in batches (rule 13). Also the 50 steps that give a doneness cue such as "until fragrant" or "until the oil separates" but no time: each gains a time range, which Cook Mode then turns into a timer (ADR-0016 rule 4). Of 793 steps with such a cue, 743 already give a time.

## Consequences

- **Easier:** cooking with dirty hands, keeping one's place, telling two timers apart, using food before it goes off, and deciding from the card alone whether a recipe is possible tonight.
- **Harder:** voice behaves differently per browser and needs testing on a real iPhone and Android phone, in a noisy kitchen. The sort key grows a term, and the latency budget (Task 3) is re-measured with stars sent. Each new recipe needs its optional ingredients marked.
- **Privacy:** speech recognition is done by the browser's vendor, not by us. The switch is off by default and says so the first time. The app never records audio or keeps the text.
- **Not changed:** the API stays stateless. Ranking without stars is unchanged except for recipes with optional ingredients, whose score now leaves those out. A recipe whose remaining core is only staples moves to the all-staples tier, as ADR-0003 rule 3 already does for any such recipe.
- **Deferred:** a wake word, voice in languages other than English, recognition on the device only (Chrome's on-device mode is not yet on every phone), use-by dates guessed from the catalog (AI plan decision D7, with the fridge photo), and reminders about starred items (push notifications).
