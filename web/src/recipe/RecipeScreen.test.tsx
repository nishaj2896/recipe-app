import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "../app/App";
import { emptyDevice, useDevice } from "../store/device";
import { DECK, detailOf, stubApi } from "../test/api";

const matar = DECK[0] as (typeof DECK)[0];

beforeEach(() => {
  useDevice.setState({
    ...emptyDevice,
    foodRulesSeen: true,
    pantry: ["paneer"],
    hydration: "ready",
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function open() {
  window.history.pushState({}, "", `/recipe/${matar.id}`);
  render(<App />);
  return userEvent.setup();
}

/** Matar paneer as a file would write it: for 2, with one to-taste ingredient. */
function written(withPhoto: boolean) {
  stubApi(undefined, (card) => ({
    ...detailOf(card),
    serves: 2,
    ingredients: [
      { id: "paneer", name: "Paneer", amount: 200, unit: "g" },
      { id: "potato", name: "Potato", amount: 0.5, unit: "medium" },
      { id: "cream", name: "Cream", amount: 0.333, unit: "cup" },
      { id: "salt", name: "Salt", amount: null, unit: null },
    ],
    steps: ["Cube the paneer.", "Simmer everything with the cream."],
    image: withPhoto
      ? {
          url: `/dishes/${card.id}.webp?v=0123456789ab`,
          alt: "Matar paneer in a bowl",
          sizes: [{ width: 800, url: `/dishes/${card.id}.webp?v=0123456789ab` }],
        }
      : null,
  }));
}

function amounts() {
  return screen
    .getAllByRole("listitem")
    .filter((row) => row.closest("ol") === null)
    .filter((row) => row.closest('[aria-label="Recipe badges"]') === null)
    .map((row) => row.textContent);
}

test("the recipe shows its amounts, numbered method and photo", async () => {
  written(true);
  open();

  expect(
    await screen.findByRole("img", { name: "Matar paneer in a bowl" }),
  ).toHaveAttribute("src", `/dishes/${matar.id}.webp?v=0123456789ab`);
  expect(screen.getByRole("group", { name: "Servings" })).toHaveTextContent("2");
  expect(amounts()).toEqual([
    "Paneer200 g",
    "Potato½ medium",
    "Cream⅓ cup",
    "Saltto taste",
  ]);
  const method = within(screen.getByRole("region", { name: "Method" })).getByRole("list");
  expect(method.tagName).toBe("OL");
  expect(
    within(method)
      .getAllByRole("listitem")
      .map((step) => step.textContent),
  ).toEqual(["Cube the paneer.", "Simmer everything with the cream."]);
});

test("changing the servings scales every amount but to-taste ones", async () => {
  written(false);
  const user = open();

  await user.click(await screen.findByRole("button", { name: "More servings" }));
  await user.click(screen.getByRole("button", { name: "More servings" }));
  await user.click(screen.getByRole("button", { name: "More servings" }));

  expect(screen.getByRole("group", { name: "Servings" })).toHaveTextContent("5");
  expect(amounts()).toEqual([
    "Paneer500 g",
    "Potato1½ medium", // 1.25 is halfway, so up
    "Cream¾ cup", // 0.8325 is nearer ¾ than ⅔
    "Saltto taste",
  ]);
});

test("the servings stay between 1 and 12", async () => {
  written(false);
  const user = open();

  const fewer = await screen.findByRole("button", { name: "Fewer servings" });
  await user.click(fewer);
  expect(fewer).toBeDisabled();
  expect(amounts()[0]).toBe("Paneer100 g");

  const more = screen.getByRole("button", { name: "More servings" });
  for (let i = 0; i < 11; i += 1) await user.click(more);
  expect(more).toBeDisabled();
  expect(screen.getByRole("group", { name: "Servings" })).toHaveTextContent("12");
  expect(amounts()[0]).toBe("Paneer1.2 kg");
});

test("the drawn bowl stands in when the photo doesn't load", async () => {
  written(true);
  open();

  fireEvent.error(await screen.findByRole("img", { name: "Matar paneer in a bowl" }));

  expect(screen.queryByRole("img", { name: "Matar paneer in a bowl" })).toBeNull();
  expect(document.querySelector('use[href="#art-bowl"]')).not.toBeNull();
});

test("a recipe synced before amounts existed shows no stepper or amounts", async () => {
  stubApi(undefined, (card) => ({
    ...detailOf(card),
    serves: null,
    ingredients: detailOf(card).ingredients.map((item) => ({
      ...item,
      amount: null,
      unit: null,
    })),
    steps: [],
  }));
  open();

  await screen.findByRole("heading", { name: "Matar Paneer" });
  expect(screen.queryByRole("group", { name: "Servings" })).toBeNull();
  expect(screen.queryByRole("region", { name: "Method" })).toBeNull();
  expect(amounts()).toEqual(["Paneer", "Potato", "Cream", "Salt"]);
});

test("a recipe with a long wait says to plan ahead", async () => {
  stubApi(undefined, (card) => ({
    ...detailOf(card),
    plan_ahead: { wait_minutes: 480, note: "soak overnight" },
  }));
  open();

  const note = await screen.findByText(/Plan ahead: soak overnight\./);
  expect(note.closest("p")).toHaveTextContent(
    "Plan ahead: soak overnight. About 8 h hands-off, not counted in the times above.",
  );
});

test("a recipe without a wait shows no plan ahead note", async () => {
  written(false);
  open();

  await screen.findByRole("heading", { name: matar.name });
  expect(screen.queryByText(/Plan ahead/)).toBeNull();
});

/** Matar paneer with cashews, and two pairings: one with nuts, one without. */
function withCashewsAndPairs() {
  const pair = (n: number, name: string, extra: object = {}) => ({
    id: `00000000-0000-4000-8000-0000000000${String(n)}`,
    name,
    total_minutes: 30,
    courses: ["rice-breads" as const],
    diet: "vegetarian" as const,
    jain: false,
    allergens: [],
    ingredient_ids: ["flour"],
    gluten_free_oats: false,
    image: null,
    plan_ahead: null,
    ...extra,
  });
  stubApi(undefined, (card) => ({
    ...detailOf(card),
    ingredients: [
      { id: "paneer", name: "Paneer", amount: 200, unit: "g" },
      { id: "cashews", name: "Cashews", amount: 12, unit: "piece" },
    ],
    allergens: [
      { allergen: "dairy", ingredients: [{ id: "paneer", name: "Paneer" }] },
      { allergen: "tree-nuts", ingredients: [{ id: "cashews", name: "Cashews" }] },
    ],
    pairs_with: [
      pair(10, "Phulka"),
      pair(11, "Kashmiri pulao", { allergens: ["tree-nuts"] }),
      pair(12, "Coconut rice", { ingredient_ids: ["rice", "coconut"] }),
      pair(13, "Chicken pulao", { diet: "non_veg" }),
    ],
  }));
}

test("with no food rules, every pairing shows and nothing is flagged", async () => {
  withCashewsAndPairs();
  open();

  const pairs = await screen.findByRole("region", { name: "Pairs well with" });
  expect(
    within(pairs)
      .getAllByRole("link")
      .map((link) => link.getAttribute("aria-label")),
  ).toEqual([
    "Phulka, 30 minutes, Vegetarian",
    "Kashmiri pulao, 30 minutes, Vegetarian",
    "Coconut rice, 30 minutes, Vegetarian",
    "Chicken pulao, 30 minutes, Non-veg",
  ]);
  expect(within(pairs).getByRole("link", { name: /Phulka/ })).toHaveAttribute(
    "href",
    "/recipe/00000000-0000-4000-8000-000000000010",
  );
  expect(screen.queryByRole("note")).not.toBeInTheDocument();
});

test("a recipe that breaks the food rules says why, and pairings that break them hide", async () => {
  useDevice.setState({
    diet: "vegetarian",
    avoidAllergens: ["tree-nuts"],
    avoidIngredients: ["coconut"],
  });
  withCashewsAndPairs();
  open();

  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent(
    "Contains tree nuts This recipe uses cashews, and your food rules say you're allergic to tree nuts.",
  );
  expect(note).toHaveTextContent(
    "It won't appear in your deck. Ready-made items can hide allergens too, so check their labels.",
  );
  expect(screen.getByText("Tree nuts")).toBeInTheDocument();

  const pairs = screen.getByRole("region", { name: "Pairs well with" });
  expect(
    within(pairs)
      .getAllByRole("link")
      .map((link) => link.getAttribute("aria-label")),
  ).toEqual(["Phulka, 30 minutes, Vegetarian"]);
});

test("an avoided ingredient and a diet are named too", async () => {
  useDevice.setState({ diet: "vegan", avoidIngredients: ["cashews"] });
  withCashewsAndPairs();
  open();

  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("Uses cashews Your food rules say you avoid it.");
  expect(note).toHaveTextContent(
    "Not for your diet Your food rules say Vegan: nothing from animals, no dairy or honey.",
  );
  expect(note).not.toHaveTextContent("Ready-made");
  expect(screen.getByText("Avoided")).toBeInTheDocument();
});

test("following a pairing opens that recipe at the top", async () => {
  const scrollTo = vi.fn();
  vi.stubGlobal("scrollTo", scrollTo);
  withCashewsAndPairs();
  const user = open();

  const pairs = await screen.findByRole("region", { name: "Pairs well with" });
  scrollTo.mockClear();
  await user.click(within(pairs).getByRole("link", { name: /Phulka/ }));

  expect(window.location.pathname).toBe("/recipe/00000000-0000-4000-8000-000000000010");
  expect(scrollTo).toHaveBeenCalledWith(0, 0);
});

const NUTRITION = {
  kcal: 420,
  protein_g: 26,
  carbs_g: 30,
  fat_g: 22,
  fibre_g: 6.5,
  sugar_g: 7.2,
  badges: ["high-protein" as const, "source-of-fibre" as const],
};

test("the recipe page shows the card's pills, the ones you chose filled", async () => {
  useDevice.setState({ highProteinOnly: true, avoidAllergens: ["gluten"] });
  stubApi(undefined, (card) => ({ ...detailOf(card), nutrition: NUTRITION }));
  open();

  const pills = await screen.findByRole("list", { name: "Recipe badges" });
  expect(
    within(pills)
      .getAllByRole("listitem")
      .map((item) => [item.textContent, item.hasAttribute("data-filled")]),
  ).toEqual([
    ["High protein", true],
    ["Gluten-free", true],
    ["Dairy-free", false],
  ]);
  // No tick: the pills carry no extra mark.
  expect(within(pills).queryByRole("img")).toBeNull();
  expect(within(pills).getByLabelText("Gluten-free, your choice")).toBeVisible();
  // Nothing to check (no hing, nothing shop-bought), so no footnote.
  expect(screen.queryByText(/No gluten in the ingredients/)).toBeNull();
});

test("oats whose only gluten is oats read as gluten-free oats", async () => {
  useDevice.setState({ avoidAllergens: ["gluten"] });
  stubApi(undefined, (card) => {
    const detail = detailOf(card);
    return {
      ...detail,
      gluten_free_oats: true,
      allergens: [
        ...detail.allergens,
        {
          allergen: "gluten" as const,
          ingredients: [{ id: "rolled-oats", name: "Rolled oats" }],
        },
      ],
      ingredients: [
        ...detail.ingredients,
        { id: "rolled-oats", name: "Rolled oats", amount: 1, unit: "cup" as const },
      ],
    };
  });
  open();

  const pills = await screen.findByRole("list", { name: "Recipe badges" });
  expect(pills).toHaveTextContent("Gluten-free *");
  expect(screen.getByText("Gluten-free rolled oats")).toBeVisible();
  expect(
    screen.getByText(/Gluten-free with gluten-free oats\./).closest("p"),
  ).toHaveTextContent("use a pack labelled gluten-free.");
  // Gluten from oats alone isn't flagged as breaking the rules.
  expect(screen.queryByText(/Contains gluten/i)).toBeNull();
});

test("a label check keeps the star and the footnote", async () => {
  useDevice.setState({ avoidAllergens: ["gluten"] });
  stubApi(undefined, (card) => {
    const detail = detailOf(card);
    return {
      ...detail,
      ingredients: [
        ...detail.ingredients,
        { id: "sambar-powder", name: "Sambar powder", amount: 1, unit: "tbsp" as const },
      ],
    };
  });
  open();

  const pills = await screen.findByRole("list", { name: "Recipe badges" });
  expect(pills).toHaveTextContent("Gluten-free *");
  expect(within(pills).getByLabelText("Gluten-free, your choice")).toBeVisible();
  expect(
    screen.getByText(/No gluten in the ingredients\./).closest("p"),
  ).toHaveTextContent(
    "No gluten in the ingredients. Check the label on the sambar powder.",
  );
});

test("the recipe shows nutrition per serving with % RI, badges and the note", async () => {
  stubApi(undefined, (card) => ({ ...detailOf(card), nutrition: NUTRITION }));
  open();

  const panel = await screen.findByRole("region", { name: "Nutrition per serving" });
  // The times line, in words for screen readers.
  expect(
    screen.getByText(/^\d+ minutes in all: \d+ prep, \d+ cooking\./),
  ).toBeInTheDocument();
  const strip = within(panel).getByRole("button", { name: /Per Serving · est\./ });
  // A box each, protein and fibre first (ADR-0020 rule 8 as amended).
  expect(strip).toHaveTextContent(
    "26 gProtein6.5 gFibre420kcal30 gCarbs22 gFat7.2 gSugar",
  );

  const user = userEvent.setup();
  await user.click(strip);
  const sheet = screen.getByRole("dialog", { name: "Nutrition per serving" });
  expect(sheet).toHaveTextContent("Protein26 g52% RI");
  expect(sheet).toHaveTextContent("Fibre6.5 g22% RI");
  expect(sheet).toHaveTextContent("Calories420 kcal");
  expect(sheet).toHaveTextContent("Sugar7.2 g");
  expect(within(sheet).getByText("Source of fibre")).toBeVisible();
  expect(sheet).toHaveTextContent("Estimates, not medical advice.");

  const about = within(sheet).getByRole("button", { name: /About these numbers/ });
  expect(about).toHaveAttribute("aria-expanded", "false");
  await user.click(about);
  expect(about).toHaveAttribute("aria-expanded", "true");
  expect(sheet).toHaveTextContent("Cooking oil isn't counted; ghee and butter are.");
  expect(sheet).toHaveTextContent("Sugar is total sugar: natural");
  expect(sheet).toHaveTextContent("RI is reference intake");
});

test("with calories turned off the panel drops only the calories", async () => {
  useDevice.setState({ showCalories: false });
  stubApi(undefined, (card) => ({ ...detailOf(card), nutrition: NUTRITION }));
  open();

  const panel = await screen.findByRole("region", { name: "Nutrition per serving" });
  expect(panel).not.toHaveTextContent("kcal");
  await userEvent
    .setup()
    .click(within(panel).getByRole("button", { name: /Per Serving/ }));
  const sheet = screen.getByRole("dialog", { name: "Nutrition per serving" });
  expect(sheet).not.toHaveTextContent("kcal");
  expect(sheet).toHaveTextContent("Protein26 g");
  expect(within(sheet).getByText("High protein")).toBeVisible();
});

test("a recipe without nutrition shows no panel", async () => {
  written(false);
  open();

  expect(await screen.findByText("Cube the paneer.")).toBeVisible();
  expect(screen.queryByRole("region", { name: "Nutrition per serving" })).toBeNull();
});

test("a gluten-free recipe says so, and flags hing when it uses it", async () => {
  stubApi(undefined, (card) => {
    const detail = detailOf(card);
    return {
      ...detail,
      allergens: [{ allergen: "dairy" as const, ingredients: [] }],
      ingredients: [
        ...detail.ingredients,
        { id: "asafoetida", name: "Asafoetida", amount: 1, unit: "pinch" as const },
      ],
    };
  });
  open();

  const tags = await screen.findByRole("list", { name: "Recipe badges" });
  expect(tags).toHaveTextContent("Gluten-free *");
  expect(tags).not.toHaveTextContent("Dairy-free");
  expect(
    screen.getByText(/No gluten in the ingredients\./).closest("p"),
  ).toHaveTextContent("Hing is often cut with wheat flour: use a gluten-free brand.");
  expect(screen.getByText(/· gluten-free brand$/)).toBeVisible();
});
