import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "../app/App";
import { emptyDevice, useDevice } from "../store/device";
import { DECK, detailOf, stubApi } from "../test/api";
import { useTimers } from "./timers";

const matar = DECK[0] as (typeof DECK)[0];

/** A fake screen Wake Lock that records requests and live locks. */
function fakeWakeLock(refuse = false) {
  const live = new Set<EventTarget>();
  const request = vi.fn(() => {
    if (refuse) return Promise.reject(new DOMException("No", "NotAllowedError"));
    const lock = new EventTarget() as WakeLockSentinel;
    Object.assign(lock, {
      release: vi.fn(() => {
        live.delete(lock);
        lock.dispatchEvent(new Event("release"));
        return Promise.resolve();
      }),
    });
    live.add(lock);
    return Promise.resolve(lock);
  });
  Object.defineProperty(navigator, "wakeLock", {
    configurable: true,
    value: { request },
  });
  return { request, live };
}

function setVisibility(state: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => state,
  });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  useTimers.setState({ timers: [] });
  useDevice.setState({
    ...emptyDevice,
    foodRulesSeen: true,
    pantry: ["paneer"],
    hydration: "ready",
  });
  stubApi(undefined, (card) => ({
    ...detailOf(card),
    serves: 2,
    ingredients: [
      { id: "paneer", name: "Paneer", amount: 200, unit: "g" },
      { id: "salt", name: "Salt", amount: null, unit: null },
    ],
    steps: ["Cube the paneer.", "Simmer for 10 minutes."],
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  // Back to jsdom's own: no Wake Lock, page visible.
  Reflect.deleteProperty(navigator, "wakeLock");
  setVisibility("visible");
});

function openAt(path: string) {
  window.history.pushState({}, "", path);
  render(<App />);
  return userEvent.setup();
}

test("Start cooking opens Cook Mode at the chosen servings, one card at a time", async () => {
  const user = openAt(`/recipe/${matar.id}`);
  await user.click(await screen.findByRole("button", { name: "More servings" }));
  await user.click(await screen.findByRole("button", { name: "More servings" }));
  await user.click(screen.getByRole("button", { name: "Start cooking" }));

  expect(await screen.findByRole("heading", { name: "Get ready" })).toBeVisible();
  expect(screen.getByRole("group", { name: "Servings" })).toHaveTextContent("For−4+");
  expect(screen.getByText("400 g")).toBeVisible();
  expect(screen.getByText("to taste")).toBeVisible();
  expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();

  await user.click(screen.getByRole("button", { name: "Start" }));
  expect(screen.getByRole("heading", { name: "Step 1 of 2" })).toHaveFocus();
  expect(screen.getByText("Cube the paneer.")).toBeVisible();
  // The step names paneer, so its amount is under the step.
  expect(screen.getByRole("list", { name: "In this step" })).toHaveTextContent(
    "Paneer400 g",
  );

  await user.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText("Simmer for 10 minutes.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Next" })).not.toBeInTheDocument();

  // Done goes back to the recipe, still at 4 servings.
  await user.click(screen.getByRole("button", { name: "Done" }));
  expect(await screen.findByRole("heading", { name: matar.name })).toBeVisible();
  expect(screen.getByRole("group", { name: "Servings" })).toHaveTextContent("4");
  expect(window.location.search).toBe("?serves=4");
});

test("arrow keys and sideways swipes turn the card; a vertical drag doesn't", async () => {
  openAt(`/cook/${matar.id}`);
  const card = (await screen.findByRole("heading", { name: "Get ready" })).closest(
    "section",
  ) as HTMLElement;

  fireEvent.keyDown(window, { key: "ArrowRight" });
  expect(screen.getByRole("heading", { name: "Step 1 of 2" })).toBeVisible();
  fireEvent.keyDown(window, { key: "ArrowLeft" });
  expect(screen.getByRole("heading", { name: "Get ready" })).toBeVisible();
  // Alt+→ and Cmd+→ belong to the browser.
  fireEvent.keyDown(window, { key: "ArrowRight", altKey: true });
  fireEvent.keyDown(window, { key: "ArrowRight", metaKey: true });
  expect(screen.getByRole("heading", { name: "Get ready" })).toBeVisible();

  fireEvent.pointerDown(card, { clientX: 300, clientY: 200 });
  fireEvent.pointerUp(card, { clientX: 100, clientY: 210 });
  expect(screen.getByRole("heading", { name: "Step 1 of 2" })).toBeVisible();

  fireEvent.pointerDown(card, { clientX: 200, clientY: 100 });
  fireEvent.pointerUp(card, { clientX: 120, clientY: 400 });
  expect(screen.getByRole("heading", { name: "Step 1 of 2" })).toBeVisible();

  fireEvent.pointerDown(card, { clientX: 100, clientY: 200 });
  fireEvent.pointerUp(card, { clientX: 300, clientY: 200 });
  expect(screen.getByRole("heading", { name: "Get ready" })).toBeVisible();
});

test("a link with no servings shows the written size, and a bad one is ignored", async () => {
  openAt(`/cook/${matar.id}?serves=99`);
  expect(await screen.findByRole("group", { name: "Servings" })).toHaveTextContent("2");
  expect(screen.getByText("200 g")).toBeVisible();
});

test("the screen is kept on, asked again after the page was hidden, and let go on close", async () => {
  const { request, live } = fakeWakeLock();
  const user = openAt(`/cook/${matar.id}`);
  await screen.findByRole("heading", { name: "Get ready" });
  await act(() => Promise.resolve());
  expect(request).toHaveBeenCalledWith("screen");
  expect(live.size).toBe(1);
  expect(screen.queryByText(/may lock the screen/)).not.toBeInTheDocument();

  // The browser drops the lock when the page is hidden.
  setVisibility("hidden");
  for (const lock of live) await (lock as WakeLockSentinel).release();
  expect(request).toHaveBeenCalledTimes(1);
  await act(async () => {
    setVisibility("visible");
    await Promise.resolve();
  });
  expect(request).toHaveBeenCalledTimes(2);
  expect(live.size).toBe(1);

  await user.click(screen.getByRole("button", { name: "Close" }));
  await act(() => Promise.resolve());
  expect(live.size).toBe(0);
});

test("without a Wake Lock, Cook Mode works and says the screen may lock", async () => {
  const user = openAt(`/cook/${matar.id}`);
  expect(
    await screen.findByText("Your phone may lock the screen while you cook."),
  ).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Start" }));
  expect(screen.getByText("Cube the paneer.")).toBeVisible();
});

test("a refused Wake Lock says the same", async () => {
  fakeWakeLock(true);
  openAt(`/cook/${matar.id}`);
  expect(await screen.findByText(/may lock the screen/)).toBeVisible();
});

test("servings change in Cook Mode, and Back takes them to the recipe screen", async () => {
  const user = openAt(`/recipe/${matar.id}`);
  await user.click(await screen.findByRole("button", { name: "Start cooking" }));
  await screen.findByRole("heading", { name: "Get ready" });
  expect(screen.getByText("200 g")).toBeVisible();

  await user.click(screen.getByRole("button", { name: "More servings" }));
  expect(screen.getByText("300 g")).toBeVisible();
  expect(window.location.search).toBe("?serves=3");
  await user.click(screen.getByRole("button", { name: "Start" }));
  expect(screen.getByRole("list", { name: "In this step" })).toHaveTextContent("300 g");

  // Close is the browser's Back here, which can't change the recipe's URL.
  await user.click(screen.getByRole("button", { name: "Close" }));
  expect(await screen.findByRole("heading", { name: matar.name })).toBeVisible();
  expect(screen.getByRole("group", { name: "Servings" })).toHaveTextContent("3");
  expect(screen.getByText("300 g")).toBeVisible();
  expect(window.location.search).toBe("?serves=3");
});

test("a time in a step starts a timer, which rings when it ends", async () => {
  const vibrate = vi.fn(() => true);
  Object.defineProperty(navigator, "vibrate", { configurable: true, value: vibrate });
  const user = openAt(`/cook/${matar.id}`);
  await user.click(await screen.findByRole("button", { name: "Start" }));
  // "Cube the paneer." has no time in it.
  expect(screen.queryByRole("button", { name: /^Start \d/ })).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(screen.getByRole("button", { name: "Start 10 min" }));
  expect(screen.getByRole("button", { name: "10 min timer on" })).toBeDisabled();
  const timers = screen.getByRole("list", { name: "Timers" });
  expect(timers).toHaveTextContent(/Step 2 · (10:00|9:59)/);

  // The page is told the time, not counted down: it's right after a sleep.
  const ended = Date.now() + 10 * 60 * 1000;
  vi.spyOn(Date, "now").mockReturnValue(ended);
  expect(await screen.findByRole("alert")).toHaveTextContent("Step 2 timer is done");
  expect(vibrate).toHaveBeenCalledTimes(1);

  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("list", { name: "Timers" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Start 10 min" })).toBeEnabled();
  Reflect.deleteProperty(navigator, "vibrate");
});

test("a running timer can be stopped", async () => {
  const user = openAt(`/cook/${matar.id}`);
  await user.click(await screen.findByRole("button", { name: "Start" }));
  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(screen.getByRole("button", { name: "Start 10 min" }));
  await user.click(screen.getByRole("button", { name: "Stop the step 2 timer" }));
  expect(screen.queryByRole("list", { name: "Timers" })).not.toBeInTheDocument();
});
