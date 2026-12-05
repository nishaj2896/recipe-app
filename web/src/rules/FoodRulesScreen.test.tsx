import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "../app/App";
import { emptyDevice, useDevice } from "../store/device";
import { stubApi } from "../test/api";

beforeEach(() => {
  stubApi();
  useDevice.setState({ ...emptyDevice, hydration: "ready" });
  window.history.pushState({}, "", "/");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function openFirstVisit() {
  const user = userEvent.setup();
  render(<App />);
  // The pantry sends a first visit to the food rules.
  expect(
    await screen.findByRole("heading", { name: "Your food rules" }, { timeout: 5000 }),
  ).toBeInTheDocument();
  return user;
}

test("a first visit opens the food rules once; skipping keeps them empty", async () => {
  const user = await openFirstVisit();
  expect(screen.getByText("Set up once")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Skip for now" }));

  expect(
    await screen.findByRole("searchbox", { name: "Search recipes or ingredients" }),
  ).toBeInTheDocument();
  expect(useDevice.getState()).toMatchObject({
    foodRulesSeen: true,
    diet: null,
    jain: false,
    avoidAllergens: [],
  });
});

test("Jain saves a veg diet with the Jain flag, and allergies are counted", async () => {
  const user = await openFirstVisit();

  await user.click(screen.getByRole("radio", { name: /^Jain/ }));
  // One tile stands for both nut allergens.
  const nuts = screen.getByRole("button", { name: /^Nut-free/ });
  await user.click(nuts);
  expect(nuts).toHaveAttribute("aria-pressed", "true");
  await user.click(screen.getByRole("button", { name: "Save · avoiding 2" }));

  expect(useDevice.getState()).toMatchObject({
    foodRulesSeen: true,
    diet: "vegetarian",
    jain: true,
    avoidAllergens: ["peanuts", "tree-nuts"],
  });
  expect(
    await screen.findByRole("searchbox", { name: "Search recipes or ingredients" }),
  ).toBeInTheDocument();
});

test("Gluten-free brings the note about hing", async () => {
  const user = await openFirstVisit();
  expect(screen.queryByText(/is often cut with wheat flour/)).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: /^Gluten-free/ }));

  expect(screen.getByRole("note")).toHaveTextContent(
    "Hing (asafoetida) is often cut with wheat flour.",
  );
});

test("No onion, garlic and the other allergens save with the rest", async () => {
  const user = await openFirstVisit();

  await user.click(screen.getByRole("button", { name: /^No onion, garlic/ }));
  const more = screen.getByRole("button", { name: /^\d+ more/ });
  expect(more).toHaveAttribute("aria-expanded", "false");
  await user.click(more);
  await user.click(screen.getByRole("button", { name: "Sesame" }));
  expect(more).toHaveTextContent("1 on");
  await user.click(screen.getByRole("button", { name: "Save · avoiding 2" }));

  expect(useDevice.getState()).toMatchObject({
    noOnionGarlic: true,
    avoidAllergens: ["sesame"],
  });
});

test("any ingredient can be avoided, staples included, and taken off again", async () => {
  const user = await openFirstVisit();

  await user.click(screen.getByRole("button", { name: "+ Search any ingredient" }));
  const search = screen.getByRole("searchbox", { name: "Search an ingredient to avoid" });
  expect(search).toHaveFocus();
  await user.type(search, "sal");
  await user.click(screen.getByRole("button", { name: "Avoid Salt" }));
  await user.type(search, "brinj");
  await user.click(screen.getByRole("button", { name: "Avoid Brinjal" }));

  const avoided = screen.getByRole("group", { name: "Ingredients you avoid" });
  await user.click(within(avoided).getByRole("button", { name: "Stop avoiding Salt" }));
  await user.click(screen.getByRole("button", { name: "Save · avoiding 1" }));

  expect(useDevice.getState().avoidIngredients).toEqual(["brinjal"]);
});

test("at 50 avoided ingredients the search gives way to a note", async () => {
  const fifty = Array.from({ length: 50 }, (_, index) => `gone-${String(index)}`);
  useDevice.setState({ foodRulesSeen: true, avoidIngredients: fifty });
  window.history.pushState({}, "", "/food-rules");
  const user = userEvent.setup();
  render(<App />);

  expect(
    await screen.findByText(/You can avoid up to 50 ingredients/),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "+ Search any ingredient" }),
  ).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Stop avoiding gone-0" }));
  expect(
    screen.getByRole("button", { name: "+ Search any ingredient" }),
  ).toBeInTheDocument();
});

test("from the profile, the saved rules show and Back keeps them as they were", async () => {
  useDevice.setState({
    foodRulesSeen: true,
    diet: "vegan",
    avoidAllergens: ["soy"],
    avoidIngredients: ["paneer"],
  });
  window.history.pushState({}, "", "/food-rules");
  const user = userEvent.setup();
  render(<App />);

  expect(await screen.findByRole("radio", { name: /^Vegan/ })).toBeChecked();
  // Soy is under "more", which shows how many are on.
  expect(
    screen.getByRole("button", { name: /^\d+ more\s*·\s*1 on/ }),
  ).toBeInTheDocument();
  expect(
    await screen.findByRole("button", { name: "Stop avoiding Paneer" }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Skip for now" })).not.toBeInTheDocument();

  await user.click(screen.getByRole("radio", { name: /^Anything/ }));
  await user.click(screen.getByRole("button", { name: "Back without saving" }));

  expect(useDevice.getState().diet).toBe("vegan");
  expect(
    await screen.findByRole("searchbox", { name: "Search recipes or ingredients" }),
  ).toBeInTheDocument();
});

test("Show calories and the badge rules save only with Save", async () => {
  useDevice.setState({ foodRulesSeen: true });
  window.history.pushState({}, "", "/food-rules");
  const user = userEvent.setup();
  render(<App />);

  const toggle = await screen.findByRole("switch", { name: /^Show calories/ });
  expect(toggle).toBeChecked();
  await user.click(toggle);
  expect(useDevice.getState().showCalories).toBe(true);

  await user.click(screen.getByRole("switch", { name: /^High protein/ }));
  await user.click(screen.getByRole("switch", { name: /^Iron-rich/ }));
  await user.click(screen.getByRole("switch", { name: /^Lighter on carbs/ }));
  await user.click(screen.getByRole("button", { name: "Save" }));

  expect(useDevice.getState()).toMatchObject({
    showCalories: false,
    highProteinOnly: true,
    highFibreOnly: false,
    ironRichOnly: true,
    lighterCarbsOnly: true,
  });
});

test("Quick is the mood screen's 30 m limit", async () => {
  useDevice.setState({
    foodRulesSeen: true,
    mood: { courses: ["mains"], time: "any", moods: [], weather: [] },
  });
  window.history.pushState({}, "", "/food-rules");
  const user = userEvent.setup();
  render(<App />);

  const quick = await screen.findByRole("switch", { name: /^Quick/ });
  expect(quick).not.toBeChecked();
  await user.click(quick);
  await user.click(screen.getByRole("button", { name: "Save" }));

  expect(useDevice.getState().mood).toEqual({
    courses: ["mains"],
    time: "30",
    moods: [],
    weather: [],
  });
});

test("Quick shows on for a 15 m pick, and saving leaves that pick alone", async () => {
  useDevice.setState({
    foodRulesSeen: true,
    mood: { courses: [], time: "15", moods: [], weather: [] },
  });
  window.history.pushState({}, "", "/food-rules");
  const user = userEvent.setup();
  render(<App />);

  expect(await screen.findByRole("switch", { name: /^Quick/ })).toBeChecked();
  await user.click(screen.getByRole("button", { name: "Save" }));

  expect(useDevice.getState().mood.time).toBe("15");
});
