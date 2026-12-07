import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "../app/App";
import { emptyDevice, useDevice } from "../store/device";
import { DECK, stubApi } from "../test/api";
import { resetInstall, watchInstall } from "./install";

watchInstall(window);

beforeEach(() => {
  stubApi();
  useDevice.setState({
    ...emptyDevice,
    foodRulesSeen: true,
    pantry: ["paneer"],
    saved: [DECK[0]?.id ?? ""],
    hydration: "ready",
  });
  window.history.pushState({}, "", "/saved");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  resetInstall();
});

/** Chrome offering to install, as `beforeinstallprompt`. */
function offerInstall(outcome: "accepted" | "dismissed" = "accepted") {
  const prompt = vi.fn(() => Promise.resolve());
  const event = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
    prompt,
    userChoice: Promise.resolve({ outcome }),
  });
  act(() => {
    window.dispatchEvent(event);
  });
  return { prompt, event };
}

const nudge = () => screen.queryByRole("complementary", { name: "Add to home screen" });
/** Waits for the nudge: it appears after React commits the install offer. */
const findNudge = () =>
  screen.findByRole("complementary", { name: "Add to home screen" });

test("once Chrome offers to install, the cookbook suggests it, and Install opens the dialog", async () => {
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "Your cookbook" });
  expect(nudge()).toBeNull();

  const { prompt, event } = offerInstall();
  // Chrome's own mini-infobar is held back.
  expect(event.defaultPrevented).toBe(true);
  expect(await findNudge()).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Install" }));

  expect(prompt).toHaveBeenCalledTimes(1);
  // The event is spent: the nudge goes until Chrome offers again.
  expect(nudge()).toBeNull();
});

test("Not now hides the nudge for good", async () => {
  const user = userEvent.setup();
  render(<App />);
  offerInstall();

  await user.click(await screen.findByRole("button", { name: "Not now" }));

  expect(nudge()).toBeNull();
  expect(useDevice.getState().installNudgeDismissed).toBe(true);
});

test("an iPhone gets the tip to back up first, then restore in the app (#55)", async () => {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1",
  );
  render(<App />);

  expect(await screen.findByText("Matar Paneer")).toBeInTheDocument();
  const tip = await findNudge();
  expect(tip).toHaveTextContent("Back up here first: the home-screen app starts empty.");
  expect(tip).toHaveTextContent("Add to Home Screen");
  expect(within(tip).getByRole("button", { name: "Back up" })).toBeInTheDocument();
  expect(within(tip).queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
});

test("nothing is suggested before the first save, or once installed", async () => {
  useDevice.setState({ saved: [] });
  render(<App />);
  offerInstall();
  await screen.findByText(/Recipes you swipe right on land here/);
  expect(nudge()).toBeNull();

  act(() => {
    useDevice.setState({ saved: [DECK[0]?.id ?? ""] });
  });
  expect(await findNudge()).toBeInTheDocument();

  act(() => {
    window.dispatchEvent(new Event("appinstalled"));
  });
  expect(nudge()).toBeNull();
});
