import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "../app/App";
import { emptyDevice, useDevice } from "../store/device";
import { DECK, recipe, type SearchHandler, stubApi } from "../test/api";

const [matar, aloo] = DECK as [(typeof DECK)[0], (typeof DECK)[0], (typeof DECK)[0]];

beforeEach(() => {
  useDevice.setState({
    ...emptyDevice,
    foodRulesSeen: true,
    pantry: ["paneer", "potato", "egg", "milk"],
    hydration: "ready",
  });
  window.history.pushState({}, "", "/deck");
});

let dealtOnce = false;

afterEach(() => {
  vi.unstubAllGlobals();
  dealtOnce = false;
});

/** Opens the deck and skips the cooking scene once the cards are ready. */
async function openDeck(search?: SearchHandler) {
  const api = stubApi(search);
  const user = userEvent.setup();
  render(<App />);
  // A cold run transforms the lazy deck chunk here, which can pass 1 s.
  expect(
    await screen.findByText(/Cooking up ideas/, undefined, { timeout: 5000 }),
  ).toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: "Skip" }));
  // Let the scene fade out, so a later search's scene is the only one.
  await waitFor(() => {
    expect(screen.queryByText(/Cooking up ideas/)).not.toBeInTheDocument();
  });
  return { user, api };
}

const topCard = () => screen.getByRole("article");
const nextButton = () => screen.getByRole("button", { name: "Next recipe" });
const backButton = () => screen.getByRole("button", { name: "Previous recipe" });

async function nextCardIs(name: string) {
  await waitFor(
    () => {
      expect(topCard()).toHaveAccessibleName(name);
    },
    { timeout: 3000 },
  );
}

test("the search sends the pantry and the staples you're out of, and never a hidden list", async () => {
  useDevice.setState({ outOfStaples: ["salt"], hidden: ["an-old-skip"] });
  const { api } = await openDeck();

  expect(api.searches[0]).toEqual({
    limit: 20,
    ingredient_ids: ["paneer", "potato", "egg", "milk"],
    excluded_staples: ["salt"],
    // Recipes hidden before browsing replaced skipping are dealt again.
    hidden_recipe_ids: [],
    diet: null,
    max_total_minutes: null,
    min_total_minutes: null,
    jain: false,
    avoid_allergens: [],
    avoid_ingredient_ids: [],
    courses: [],
    moods: [],
    weather: [],
    cursor: null,
  });
  expect(api.searches[0]).not.toHaveProperty("high_protein");
  expect(api.searches[0]).not.toHaveProperty("high_fibre");
});

test("a card shows the match, what you have, and the one thing you're missing", async () => {
  await openDeck();
  const card = topCard();

  expect(card).toHaveAccessibleName("Matar Paneer");
  expect(within(card).getByRole("img", { name: "67% match" })).toBeInTheDocument();
  expect(card).toHaveTextContent("You have paneer, potato + staples");
  expect(card).toHaveTextContent("Add cream → 100% match");
  expect(card).toHaveTextContent("30 m");
  expect(screen.getByText("Your deck · 1 of 3")).toBeInTheDocument();
});

test("the next and back buttons move through the deck, and nothing is saved or hidden", async () => {
  const { user } = await openDeck();
  expect(backButton()).toBeDisabled();

  await user.click(nextButton());
  await nextCardIs("Aloo Gobi");
  expect(screen.getByText("Your deck · 2 of 3")).toBeInTheDocument();
  await user.click(nextButton());
  await nextCardIs("Egg Bhurji");
  await user.click(backButton());
  await nextCardIs("Aloo Gobi");
  await user.click(backButton());
  await nextCardIs("Matar Paneer");

  expect(backButton()).toBeDisabled();
  expect(useDevice.getState()).toMatchObject({ saved: [], hidden: [] });
});

test("the arrow keys move too: right for the next, left to go back", async () => {
  const { user } = await openDeck();

  await user.keyboard("{ArrowRight}");
  await nextCardIs("Aloo Gobi");
  await user.keyboard("{ArrowRight}");
  await nextCardIs("Egg Bhurji");
  await user.keyboard("{ArrowLeft}");
  await nextCardIs("Aloo Gobi");

  expect(useDevice.getState()).toMatchObject({ saved: [], hidden: [] });
});

test("left from the first recipe stays on it", async () => {
  const { user } = await openDeck();

  await user.keyboard("{ArrowLeft}");
  await new Promise((resolve) => setTimeout(resolve, 600));
  expect(topCard()).toHaveAccessibleName("Matar Paneer");
});

test("browser shortcuts and held keys never move the deck", async () => {
  const { user } = await openDeck();

  await user.keyboard("{Alt>}{ArrowRight}{/Alt}");
  await user.keyboard("{Meta>}{ArrowRight}{/Meta}");
  // A held key's repeats.
  fireEvent.keyDown(window, { key: "ArrowRight", repeat: true });
  // Long enough for a slide to land, had one started.
  await new Promise((resolve) => setTimeout(resolve, 1000));

  expect(topCard()).toHaveAccessibleName("Matar Paneer");
});

test("the heart saves the recipe on screen, stays on it, and unsaves on a second tap", async () => {
  const { user } = await openDeck();
  const heart = screen.getByRole("button", { name: "Save Matar Paneer" });
  expect(heart).toHaveAttribute("aria-pressed", "false");

  await user.click(heart);
  expect(useDevice.getState().saved).toEqual([matar.id]);
  expect(heart).toHaveAttribute("aria-pressed", "true");
  expect(topCard()).toHaveAccessibleName("Matar Paneer");
  expect(screen.getByText(/Saved to your cookbook/)).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "Your cookbook: 1 saved" }),
  ).toBeInTheDocument();

  await user.click(heart);
  expect(useDevice.getState().saved).toEqual([]);
  expect(heart).toHaveAttribute("aria-pressed", "false");
});

test("tapping the card opens the recipe too", async () => {
  const { user } = await openDeck();

  await user.click(topCard());
  const sheet = await screen.findByRole("dialog", { name: "About this recipe" });
  expect(
    await within(sheet).findByRole("heading", { level: 3, name: "Matar Paneer" }),
  ).toBeInTheDocument();
});

test("the recipe sheet has no Start cooking: leaving would lose the deck's place", async () => {
  const { user } = await openDeck();

  await user.click(screen.getByRole("button", { name: "About Matar Paneer" }));
  const sheet = await screen.findByRole("dialog", { name: "About this recipe" });
  await within(sheet).findByRole("heading", { level: 3, name: "Matar Paneer" });
  // Cook Mode starts from the recipe screen only (ADR-0016 rule 1, Nisha 2 Dec).
  expect(within(sheet).queryByRole("button", { name: "Start cooking" })).toBeNull();
});

test("the info button opens the recipe, and saving there keeps the deck where it is", async () => {
  const { user } = await openDeck();

  await user.click(screen.getByRole("button", { name: "About Matar Paneer" }));
  const sheet = await screen.findByRole("dialog", { name: "About this recipe" });
  // The sheet's own title is the h2, so the recipe's name comes one level down.
  expect(
    await within(sheet).findByRole("heading", { level: 3, name: "Matar Paneer" }),
  ).toBeInTheDocument();
  expect(
    await within(sheet).findByRole("region", { name: "You have" }),
  ).toHaveTextContent("Paneer");

  await user.click(within(sheet).getByRole("button", { name: "Save" }));
  expect(useDevice.getState().saved).toEqual([matar.id]);
  expect(within(sheet).getByRole("button", { name: "Saved" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  await user.click(within(sheet).getByRole("button", { name: "Next recipe" }));
  await nextCardIs("Aloo Gobi");
});

test("a screen reader hears the deal, every move and every save", async () => {
  const { user } = await openDeck();
  const status = () =>
    screen
      .getAllByRole("status")
      .find((element) =>
        element.textContent.match(/Your deck has|No\. |Saved|Removed|every match/),
      );

  // The first card is spoken when the deal appears.
  expect(status()).toHaveTextContent(
    /^Your deck has 3 recipes\. First: Matar Paneer, 67% match, missing cream\.$/,
  );

  await user.keyboard("{ArrowRight}");
  await nextCardIs("Aloo Gobi");
  expect(status()).toHaveTextContent(
    /^No\. 2: Aloo Gobi, \d+% match, missing cauliflower, cream\.$/,
  );

  await user.click(screen.getByRole("button", { name: "Save Aloo Gobi" }));
  expect(status()).toHaveTextContent("Saved Aloo Gobi to your cookbook.");
});

test("the back and next buttons name their keys", async () => {
  await openDeck();

  expect(nextButton()).toHaveAttribute("aria-keyshortcuts", "ArrowRight");
  expect(backButton()).toHaveAttribute("aria-keyshortcuts", "ArrowLeft");
});

test("recipes saved earlier are still dealt, with the heart filled", async () => {
  useDevice.setState({ saved: [aloo.id] });
  const { user } = await openDeck();

  expect(screen.getByText("Your deck · 1 of 3")).toBeInTheDocument();
  await user.click(nextButton());
  await nextCardIs("Aloo Gobi");
  expect(screen.getByRole("button", { name: "Save Aloo Gobi" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("after the last recipe comes the closing page, with what to buy for the saves", async () => {
  const { user } = await openDeck();

  await user.click(screen.getByRole("button", { name: "Save Matar Paneer" }));
  await user.click(nextButton());
  await nextCardIs("Aloo Gobi");
  await user.click(screen.getByRole("button", { name: "Save Aloo Gobi" }));
  await user.click(nextButton());
  await nextCardIs("Egg Bhurji");
  await user.click(nextButton());

  expect(
    await screen.findByRole("heading", { name: "That's every match for now" }),
  ).toBeInTheDocument();
  expect(nextButton()).toBeDisabled();
  expect(backButton()).toBeEnabled();
  expect(
    screen.getByText(/You've seen all 3 recipes for this pantry/),
  ).toBeInTheDocument();
  expect(screen.getByText("You saved 2 recipes.")).toBeInTheDocument();
  const items = within(screen.getByRole("list")).getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "Cream2 recipes",
    "Cauliflower1 recipe",
  ]);
  expect(useDevice.getState().hidden).toEqual([]);

  // Back goes to the last recipe; "Back to No. 01" to the first.
  await user.keyboard("{ArrowLeft}");
  await nextCardIs("Egg Bhurji");
  await user.keyboard("{ArrowRight}");
  await user.click(await screen.findByRole("button", { name: "Back to No. 01" }));
  await nextCardIs("Matar Paneer");
});

test("the next page loads as the end comes near, and joins the same deck", async () => {
  const second = recipe(4, "Palak Paneer", ["paneer"], ["spinach"]);
  const { user, api } = await openDeck((body) =>
    body.cursor
      ? { results: [second], next_cursor: null, ignored_ingredients: [] }
      : { results: [matar], next_cursor: "page-2", ignored_ingredients: [] },
  );

  await waitFor(() => {
    expect(api.searches[1]).toMatchObject({ cursor: "page-2", hidden_recipe_ids: [] });
  });
  await user.click(nextButton());
  await nextCardIs("Palak Paneer");
  expect(screen.getByText("Your deck · 2 of 2")).toBeInTheDocument();
  await user.click(backButton());
  await nextCardIs("Matar Paneer");
});

test("a next page that fails says so after the last recipe, with Try again", async () => {
  const second = recipe(4, "Palak Paneer", ["paneer"], ["spinach"]);
  let fail = true;
  const { user } = await openDeck((body) => {
    if (!body.cursor)
      return { results: [matar], next_cursor: "page-2", ignored_ingredients: [] };
    if (fail) return new Response("oops", { status: 500 });
    return { results: [second], next_cursor: null, ignored_ingredients: [] };
  });

  await user.click(nextButton());
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("We couldn't find recipes just now.");

  // The buttons stay: back works from here, the rest wait for a recipe.
  expect(nextButton()).toBeDisabled();
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "About" })).toBeDisabled();
  await user.click(backButton());
  await nextCardIs("Matar Paneer");
  await user.click(nextButton());

  fail = false;
  await user.click(
    within(await screen.findByRole("alert")).getByRole("button", { name: "Try again" }),
  );
  await nextCardIs("Palak Paneer");
  // The recipe that replaced the message is spoken.
  await waitFor(() => {
    expect(
      screen
        .getAllByRole("status")
        .some((s) => /^No\. 2: Palak Paneer/.test(s.textContent)),
    ).toBe(true);
  });
});

test("a next page that fails while the cooking scene plays still lets the deck show", async () => {
  const api = stubApi((body) =>
    body.cursor
      ? new Response("oops", { status: 500 })
      : { results: [matar], next_cursor: "page-2", ignored_ingredients: [] },
  );
  render(<App />);
  expect(
    await screen.findByText(/Cooking up ideas/, undefined, { timeout: 5000 }),
  ).toBeInTheDocument();
  // The next page fails before the scene ends; the scene still plays out
  // and hands over to the deck.
  await waitFor(() => {
    expect(api.searches).toHaveLength(2);
  });
  await nextCardIs("Matar Paneer");
  expect(nextButton()).toBeEnabled();
});

test("a stale cursor deals a fresh deck from the first recipe", async () => {
  const { user } = await openDeck((body) => {
    if (body.cursor) {
      return Response.json(
        { type: "/problems/cursor-expired", title: "Cursor expired", status: 422 },
        { status: 422, headers: { "content-type": "application/problem+json" } },
      );
    }
    const results = dealtOnce ? DECK : [matar];
    dealtOnce = true;
    return { results, next_cursor: "page-2", ignored_ingredients: [] };
  });

  await user.click(nextButton());
  await user.click(await screen.findByRole("button", { name: "Deal a fresh deck" }));
  await user.click(await screen.findByRole("button", { name: "Skip" }));

  await nextCardIs("Matar Paneer");
  expect(screen.getByText("Your deck · 1 of 3")).toBeInTheDocument();
});

test("pantry items the API now ignores are taken out, and the user is told", async () => {
  await openDeck(() => ({
    results: DECK,
    next_cursor: null,
    ignored_ingredients: [
      { id: "milk", name: "Milk", reason: "retired" },
      // A staple the cook added on purpose stays, and isn't announced.
      { id: "egg", name: "Egg", reason: "now_staple" },
      // Sent as out of stock, never in the pantry: not announced.
      { id: "old-spice", name: "Old spice", reason: "retired" },
    ],
  }));

  expect(screen.getByText(/We took milk out of your pantry:/)).toHaveAttribute(
    "role",
    "status",
  );
  expect(useDevice.getState().pantry).toEqual(["paneer", "potato", "egg"]);
});

test("an empty pantry is sent back to fill it, without searching", async () => {
  useDevice.setState({ pantry: [] });
  const { searches } = stubApi();
  render(<App />);

  expect(
    await screen.findByRole("heading", { name: "Your pantry is empty" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Fill your pantry" })).toHaveAttribute(
    "href",
    "/",
  );
  expect(searches).toEqual([]);
});

test("a failed search can be retried", async () => {
  let calls = 0;
  stubApi(() => {
    calls += 1;
    return calls === 1
      ? new Response(JSON.stringify({ title: "Boom", status: 500 }), {
          status: 500,
          headers: { "content-type": "application/problem+json" },
        })
      : { results: DECK, next_cursor: null, ignored_ingredients: [] };
  });
  const user = userEvent.setup();
  render(<App />);

  await user.click(await screen.findByRole("button", { name: "Try again" }));
  await user.click(await screen.findByRole("button", { name: "Skip" }));
  await nextCardIs("Matar Paneer");
});

test("an ingredient the server doesn't know yet says the list is updating (#47)", async () => {
  let calls = 0;
  stubApi(() => {
    calls += 1;
    return calls === 1
      ? new Response(
          JSON.stringify({
            type: "/problems/unknown-ingredient",
            title: "Unknown ingredient",
            status: 422,
            errors: [{ field: "ingredient_ids", message: "unknown ingredient 'x'" }],
          }),
          { status: 422, headers: { "content-type": "application/problem+json" } },
        )
      : { results: DECK, next_cursor: null, ignored_ingredients: [] };
  });
  const user = userEvent.setup();
  render(<App />);

  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("The recipe list is updating.")).toBeVisible();
  expect(within(alert).getByText("Try again in a minute.")).toBeVisible();
  await user.click(within(alert).getByRole("button", { name: "Try again" }));
  await nextCardIs("Matar Paneer");
  expect(calls).toBe(2);
});

test("an error page that isn't a problem body still offers Try again", async () => {
  stubApi(
    () =>
      new Response("<html>Bad Gateway</html>", {
        status: 502,
        headers: { "content-type": "text/html" },
      }),
  );
  render(<App />);

  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("We couldn't find recipes just now.")).toBeVisible();
  expect(within(alert).getByRole("button", { name: "Try again" })).toBeVisible();
});

test("a busy API makes the deck wait as long as Retry-After asks", async () => {
  let calls = 0;
  stubApi(() => {
    calls += 1;
    return calls === 1
      ? new Response(
          JSON.stringify({
            type: "/problems/service-unavailable",
            title: "Service unavailable",
            status: 503,
          }),
          {
            status: 503,
            headers: { "content-type": "application/problem+json", "retry-after": "1" },
          },
        )
      : { results: DECK, next_cursor: null, ignored_ingredients: [] };
  });
  const user = userEvent.setup();
  render(<App />);

  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("Our kitchen is busy right now.")).toBeVisible();
  expect(within(alert).getByRole("button", { name: "Try again in 1 s" })).toBeDisabled();

  // Enabled once the wait is over, and not before.
  const retry = await within(alert).findByRole(
    "button",
    { name: "Try again" },
    { timeout: 2000 },
  );
  expect(calls).toBe(1);
  await user.click(retry);
  await nextCardIs("Matar Paneer");
  expect(calls).toBe(2);
});

test("the first visit shows the swipe hint until the first move, then never again", async () => {
  const { user } = await openDeck();

  expect(
    within(topCard()).getByText("Swipe left for the next recipe, right to go back"),
  ).toBeVisible();

  await user.click(nextButton());
  await nextCardIs("Aloo Gobi");
  expect(within(topCard()).queryByText(/Swipe left/)).not.toBeInTheDocument();
  expect(useDevice.getState().swipeHintSeen).toBe(true);
});

test("the hint isn't shown once the user has moved before", async () => {
  useDevice.setState({ swipeHintSeen: true });
  await openDeck();

  expect(within(topCard()).queryByText(/Swipe left/)).not.toBeInTheDocument();
  // The quiet reminder under the deck stays.
  expect(
    screen.getByText("Swipe left for the next, right to go back"),
  ).toBeInTheDocument();
});

test("the food rules and mood picks are sent, and the chips name them", async () => {
  useDevice.setState({
    diet: "vegetarian",
    jain: true,
    avoidAllergens: ["peanuts"],
    mood: {
      courses: ["snacks-starters"],
      time: "30",
      moods: ["spicy", "tangy"],
      weather: ["rainy-day-cosy"],
    },
  });
  const { api } = await openDeck();

  expect(api.searches[0]).toMatchObject({
    diet: "vegetarian",
    jain: true,
    avoid_allergens: ["peanuts"],
    avoid_ingredient_ids: [],
    courses: ["snacks-starters"],
    min_total_minutes: null,
    max_total_minutes: 30,
    moods: ["spicy", "tangy"],
    weather: ["rainy-day-cosy"],
  });
  expect(
    screen.getByRole("link", { name: "Your food rules: Jain · No peanuts" }),
  ).toHaveAttribute("href", "/food-rules");
  expect(
    screen.getByRole("link", {
      name: "Your picks: Snacks · 30 minutes · Spicy, Tangy · Rainy-day cosy",
    }),
  ).toHaveAttribute("href", "/mood");
});

test("a card that suits the weather picked says so, and shows the picked moods it has", async () => {
  useDevice.setState({
    mood: {
      courses: [],
      time: "any",
      moods: ["comforting"],
      weather: ["rainy-day-cosy"],
    },
  });
  await openDeck(() => ({
    results: [{ ...matar, weather_fit: true, moods: ["comforting"], in_mood: true }],
    next_cursor: null,
    ignored_ingredients: [],
  }));

  expect(within(topCard()).getByText("Rainy-day pick")).toBeInTheDocument();
  expect(within(topCard()).getByText("Comforting")).toBeInTheDocument();
});

test("a short first deck offers more without courses, and keeps the moods", async () => {
  useDevice.setState({
    mood: { courses: ["mains"], time: "15", moods: ["spicy"], weather: [] },
  });
  const inMood = DECK.map((card) => ({ ...card, in_mood: true }));
  const { user, api } = await openDeck((body) => ({
    // Fewer than 5 with courses, the whole deck without.
    results: body.courses.length > 0 ? inMood.slice(0, 1) : inMood,
    next_cursor: null,
    ignored_ingredients: [],
  }));

  await user.click(nextButton());
  expect(
    await screen.findByText("Only 1 recipe matches your picks. Show more?"),
  ).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Show more" }));
  await user.click(await screen.findByRole("button", { name: "Skip" }));

  // Nothing was hidden, so the new deal starts from the first match again.
  await nextCardIs("Matar Paneer");
  expect(api.searches[1]).toMatchObject({
    moods: ["spicy"],
    courses: [],
    max_total_minutes: 15,
    cursor: null,
  });
  // The chip says what this deck dealt; the saved picks stay as they were.
  expect(
    screen.getByRole("link", { name: "Your picks: 15 minutes · Spicy" }),
  ).toBeInTheDocument();
  expect(useDevice.getState().mood.courses).toEqual(["mains"]);
});

test("when the courses leave nothing to cook, the deck offers every course", async () => {
  useDevice.setState({
    mood: { courses: ["desserts"], time: "any", moods: [], weather: [] },
  });
  const { user, api } = await openDeck((body) => ({
    results: body.courses.length > 0 ? [] : DECK,
    next_cursor: null,
    ignored_ingredients: [],
  }));

  expect(
    screen.getByText("No recipe matches this pantry with these picks."),
  ).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Try every course" }));
  await user.click(await screen.findByRole("button", { name: "Skip" }));

  await nextCardIs("Matar Paneer");
  expect(api.searches[1]).toMatchObject({ courses: [] });
});

test("after the recipes in the mood, a page hands off to the rest", async () => {
  useDevice.setState({
    mood: { courses: ["mains"], time: "any", moods: ["savoury"], weather: [] },
  });
  const { user } = await openDeck(() => ({
    results: [
      { ...matar, moods: ["savoury"], in_mood: true },
      { ...aloo, moods: ["creamy", "tangy"], in_mood: false },
    ],
    next_cursor: null,
    ignored_ingredients: [],
  }));

  expect(within(topCard()).getByText("Savoury")).toBeInTheDocument();
  await user.click(nextButton());
  expect(
    await screen.findByRole("heading", { name: "That's every savoury main" }),
  ).toBeInTheDocument();
  expect(
    screen.getByText(
      "You've seen the one savoury main for this pantry. More mains use what you have, in other moods.",
    ),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Change my mood" })).toHaveAttribute(
    "href",
    "/mood",
  );
  await user.click(screen.getByRole("button", { name: "Keep going" }));
  await nextCardIs("Aloo Gobi");
  // Its own moods, so it's clear why it is here; the hand-off took no number.
  expect(within(topCard()).getByText("Creamy · Tangy")).toBeInTheDocument();
  expect(screen.getByText("Your deck · 2 of 2")).toBeInTheDocument();
});

test("when nothing is in the mood, the deal opens with the hand-off page", async () => {
  useDevice.setState({
    mood: { courses: [], time: "any", moods: ["smoky"], weather: [] },
  });
  const { user } = await openDeck(() => ({
    results: DECK.map((card) => ({ ...card, in_mood: false })),
    next_cursor: null,
    ignored_ingredients: [],
  }));

  expect(
    screen.getByRole("heading", { name: "No smoky recipes for this pantry yet" }),
  ).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Show my recipes" }));
  await nextCardIs("Matar Paneer");
});

test("the food rules are never widened: a time limit alone sends you to the picks", async () => {
  useDevice.setState({
    avoidAllergens: ["dairy"],
    mood: { courses: [], time: "15", moods: [], weather: [] },
  });
  await openDeck(() => ({ results: [], next_cursor: null, ignored_ingredients: [] }));

  expect(screen.getByRole("link", { name: "Change your picks" })).toHaveAttribute(
    "href",
    "/mood",
  );
  expect(screen.queryByRole("button", { name: /Try/ })).not.toBeInTheDocument();
});

test("when a badge food rule leaves nothing to cook, the deck names it and links to the food rules", async () => {
  useDevice.setState({
    highProteinOnly: true,
    mood: { courses: [], time: "15", moods: [], weather: [] },
  });
  await openDeck(() => ({ results: [], next_cursor: null, ignored_ingredients: [] }));

  // The rule, not the pantry or the picks, is the likely reason.
  expect(
    screen.getByText("No recipe matches with High protein only."),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Change food rules" })).toHaveAttribute(
    "href",
    "/food-rules",
  );
  expect(screen.queryByText(/Add a few more ingredients/)).not.toBeInTheDocument();
  expect(
    screen.queryByRole("link", { name: "Change your picks" }),
  ).not.toBeInTheDocument();
});

test("the badge food rules are sent, and the rules chip names them", async () => {
  useDevice.setState({ highProteinOnly: true, highFibreOnly: true });
  const { api } = await openDeck();

  expect(api.searches[0]).toMatchObject({ high_protein: true, high_fibre: true });
  expect(
    screen.getByRole("link", {
      name: "Your food rules: Any diet · High protein · High fibre",
    }),
  ).toHaveAttribute("href", "/food-rules");
});
