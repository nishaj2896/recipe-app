import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "../app/App";
import { emptyDevice, useDevice } from "../store/device";
import { DECK, detailOf, stubApi } from "../test/api";

const [matar, aloo] = DECK as [(typeof DECK)[0], (typeof DECK)[0]];
const GONE = "00000000-0000-4000-8000-00000000dead";

beforeEach(() => {
  stubApi();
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

function open(path: string) {
  window.history.pushState({}, "", path);
  render(<App />);
  return userEvent.setup();
}

test("an empty cookbook points to the deck", async () => {
  open("/saved");

  expect(
    await screen.findByText("Recipes you swipe right on land here."),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Find something to cook" })).toHaveAttribute(
    "href",
    "/deck",
  );
});

test("saved recipes are listed newest first, and a missing one is kept as unavailable", async () => {
  useDevice.setState({ saved: [matar.id, GONE, aloo.id] });
  open("/saved");

  await screen.findByText("Unavailable right now");
  await screen.findByText("Matar Paneer");
  const rows = screen.getAllByRole("listitem");
  expect(rows.map((row) => row.textContent)).toEqual([
    "Aloo Gobi30 min · Vegetarian›×",
    "Unavailable right now›×",
    "Matar Paneer30 min · Vegetarian›×",
  ]);
  expect(useDevice.getState().saved).toEqual([matar.id, GONE, aloo.id]);
});

test("the cookbook loads every saved recipe in one request", async () => {
  useDevice.setState({ saved: [matar.id, GONE, aloo.id] });
  open("/saved");

  await screen.findByText("Matar Paneer");
  const calls = vi
    .mocked(fetch)
    .mock.calls.map(([request]) => new URL((request as Request).url));
  const cardRequests = calls.filter((url) => url.pathname === "/api/v1/recipes/cards");
  expect(cardRequests).toHaveLength(1);
  expect(cardRequests[0]?.searchParams.getAll("ids")).toEqual([aloo.id, GONE, matar.id]);
  expect(
    calls.some((url) => /^\/api\/v1\/recipes\/[0-9a-f-]{36}$/.test(url.pathname)),
  ).toBe(false);
});

test("a cookbook that can't load says so on each row", async () => {
  stubApi();
  const answer = vi.mocked(fetch).getMockImplementation();
  if (!answer) throw new Error("stubApi sets fetch");
  vi.mocked(fetch).mockImplementation(async (input, init) =>
    new URL((input as Request).url).pathname === "/api/v1/recipes/cards"
      ? new Response(null, { status: 503 })
      : answer(input, init),
  );
  useDevice.setState({ saved: [matar.id] });
  open("/saved");

  expect(await screen.findByText("Couldn't load this recipe")).toBeInTheDocument();
});

test("removing a recipe and undoing it asks the API for nothing more", async () => {
  useDevice.setState({ saved: [matar.id, aloo.id] });
  const user = open("/saved");
  await screen.findByText("Matar Paneer");
  const cardRequests = () =>
    vi
      .mocked(fetch)
      .mock.calls.filter(
        ([request]) =>
          new URL((request as Request).url).pathname === "/api/v1/recipes/cards",
      ).length;
  expect(cardRequests()).toBe(1);

  await user.click(
    screen.getByRole("button", { name: "Remove Aloo Gobi from your cookbook" }),
  );
  await user.click(screen.getByRole("button", { name: "Undo" }));

  expect(await screen.findByText("Aloo Gobi")).toBeInTheDocument();
  expect(screen.queryByText("Loading…")).toBeNull();
  expect(cardRequests()).toBe(1);
});

test("a saved recipe shows its photo, and one without a photo the drawn bowl", async () => {
  stubApi(undefined, (card) => ({
    ...detailOf(card),
    image:
      card.id === matar.id
        ? {
            url: `/dishes/${card.id}.webp?v=0123456789ab`,
            alt: "Matar paneer in a bowl",
            sizes: [{ width: 800, url: `/dishes/${card.id}.webp?v=0123456789ab` }],
          }
        : null,
  }));
  useDevice.setState({ saved: [matar.id, aloo.id] });
  open("/saved");

  await screen.findByText("Matar Paneer");
  const [alooRow, matarRow] = screen.getAllByRole("listitem") as [
    HTMLElement,
    HTMLElement,
  ];
  // The name is beside it, so the photo is decoration: no alt text to read twice.
  const photo = matarRow.querySelector("img");
  expect(photo).toHaveAttribute("src", `/dishes/${matar.id}.webp?v=0123456789ab`);
  expect(photo).toHaveAttribute("alt", "");
  expect(alooRow.querySelector("img")).toBeNull();
  expect(alooRow.querySelector("svg")).not.toBeNull();
});

test("a recipe can be removed from the cookbook, and the removal undone", async () => {
  useDevice.setState({ saved: [matar.id, aloo.id] });
  const user = open("/saved");

  await user.click(
    await screen.findByRole("button", { name: "Remove Matar Paneer from your cookbook" }),
  );
  expect(useDevice.getState().saved).toEqual([aloo.id]);
  expect(screen.getByRole("status")).toHaveTextContent("Removed Matar Paneer.");
  // The removed row took the focused button with it: focus moves to Undo.
  expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus();

  await user.click(screen.getByRole("button", { name: "Undo" }));
  // Back in its old place, not moved to newest.
  expect(useDevice.getState().saved).toEqual([matar.id, aloo.id]);
  expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent(
    "Put Matar Paneer back in your cookbook.",
  );
  await waitFor(() => {
    expect(screen.getByRole("link", { name: /^Matar Paneer/ })).toHaveFocus();
  });
});

test("Remove all empties the cookbook, and Undo brings every recipe back", async () => {
  useDevice.setState({ saved: [matar.id, aloo.id] });
  const user = open("/saved");

  await user.click(await screen.findByRole("button", { name: "Remove all" }));
  expect(useDevice.getState().saved).toEqual([]);
  expect(screen.getByRole("status")).toHaveTextContent("Removed 2 recipes.");
  expect(screen.getByText("Recipes you swipe right on land here.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus();

  await user.click(screen.getByRole("button", { name: "Undo" }));
  expect(useDevice.getState().saved).toEqual([matar.id, aloo.id]);
  expect(await screen.findByText("Matar Paneer")).toBeInTheDocument();
  // Focus lands on the newest recipe, the top row.
  await waitFor(() => {
    expect(screen.getByRole("link", { name: /^Aloo Gobi/ })).toHaveFocus();
  });
});

test("a recipe sorts its ingredients into have, need and assumed staples", async () => {
  useDevice.setState({ saved: [matar.id], pantry: ["paneer"] });
  open(`/recipe/${matar.id}`);

  expect(
    await screen.findByRole("heading", { level: 1, name: "Matar Paneer" }),
  ).toBeInTheDocument();
  const items = (group: string) =>
    within(screen.getByRole("region", { name: group }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
  expect(items("You have")).toEqual(["Paneer1 cup"]);
  expect(items("You'll need")).toEqual(["Potato1 cup", "Cream1 cup"]);
  expect(items("Staples we assume you have")).toEqual(["Salt1 cup"]);
});

test("staples are never shown as needed while they're still loading", async () => {
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const fetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      if (new URL(request.url).pathname === "/api/v1/staples") await gate;
      return fetch(request);
    }),
  );
  open(`/recipe/${matar.id}`);

  // The recipe arrives first; it waits for the staples rather than guess.
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(screen.getByText("Loading the recipe…")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "You'll need" })).toBeNull();

  release();
  const assumed = await screen.findByRole("region", {
    name: "Staples we assume you have",
  });
  expect(within(assumed).getByText("Salt")).toBeInTheDocument();
});

test("a staple you're out of moves to what you'll need", async () => {
  useDevice.setState({ outOfStaples: ["salt"] });
  open(`/recipe/${matar.id}`);

  const need = await screen.findByRole("region", { name: "You'll need" });
  expect(within(need).getByText("Salt")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Staples we assume you have" })).toBeNull();
});

test("the save button saves and unsaves", async () => {
  useDevice.setState({ saved: [matar.id] });
  const user = open(`/recipe/${matar.id}`);

  const button = await screen.findByRole("button", { name: "♥ Saved" });
  await user.click(button);
  expect(useDevice.getState().saved).toEqual([]);
  expect(button).toHaveAttribute("aria-pressed", "false");

  await user.click(button);
  expect(useDevice.getState().saved).toEqual([matar.id]);
});

test("a recipe the API can't find right now says so", async () => {
  open(`/recipe/${GONE}`);

  expect(
    await screen.findByText(/This recipe isn't available right now/),
  ).toBeInTheDocument();
});

test("the pantry links to the cookbook once something is saved", async () => {
  const user = open("/");
  expect(screen.queryByRole("link", { name: /Your cookbook/ })).toBeNull();

  useDevice.getState().saveRecipe(matar.id);
  await user.click(await screen.findByRole("link", { name: "Your cookbook: 1 saved" }));

  expect(
    await screen.findByRole("heading", { name: "Your cookbook" }),
  ).toBeInTheDocument();
});
