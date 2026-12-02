import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "../app/App";
import { emptyDevice, useDevice } from "../store/device";
import { DECK, stubApi } from "../test/api";

const matar = (DECK[0] as (typeof DECK)[0]).id;

beforeEach(() => {
  stubApi();
  useDevice.setState({
    ...emptyDevice,
    foodRulesSeen: true,
    pantry: ["paneer"],
    saved: [matar],
    diet: "egg",
    hydration: "ready",
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  Reflect.deleteProperty(navigator, "canShare");
  Reflect.deleteProperty(navigator, "share");
});

function openCookbook() {
  window.history.pushState({}, "", "/saved");
  const view = render(<App />);
  return { user: userEvent.setup(), view };
}

const backupFile = (data: object, name = "backup.json") =>
  new File(
    [
      JSON.stringify({
        format: "recipe-app-backup",
        version: 1,
        exported_at: "2026-12-01T10:00:00Z",
        data: {
          pantry: [],
          outOfStaples: [],
          saved: [],
          hidden: [],
          diet: null,
          jain: false,
          avoidAllergens: [],
          avoidIngredients: [],
          ...data,
        },
      }),
    ],
    name,
    { type: "application/json" },
  );

async function panel() {
  return screen.findByRole("region", { name: "Your data on this phone" });
}

test("Back up downloads a dated file holding the device data", async () => {
  const blobs: Blob[] = [];
  vi.spyOn(URL, "createObjectURL").mockImplementation((blob) => {
    blobs.push(blob as Blob);
    return "blob:backup";
  });
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  const clicked: HTMLAnchorElement[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    clicked.push(this);
  });
  const { user } = openCookbook();
  await user.click(within(await panel()).getByRole("button", { name: "Back up" }));

  expect(clicked[0]?.download).toMatch(/^recipe-app-backup-\d{4}-\d{2}-\d{2}\.json$/);
  const saved = JSON.parse(await (blobs[0] as Blob).text()) as {
    format: string;
    data: { pantry: string[]; saved: string[]; diet: string };
  };
  expect(saved.format).toBe("recipe-app-backup");
  expect(saved.data).toMatchObject({ pantry: ["paneer"], saved: [matar], diet: "egg" });
  expect(screen.getByText("Backup saved. Keep it somewhere safe.")).toBeInTheDocument();
});

test("on a phone that shares files, the backup goes to the share sheet", async () => {
  const share = vi.fn(() => Promise.resolve());
  Object.defineProperty(navigator, "canShare", { configurable: true, value: () => true });
  Object.defineProperty(navigator, "share", { configurable: true, value: share });
  const { user } = openCookbook();
  await user.click(within(await panel()).getByRole("button", { name: "Back up" }));
  expect(share).toHaveBeenCalledTimes(1);
});

test("restore shows what it adds, then merges without removing anything", async () => {
  const { user, view } = openCookbook();
  const region = await panel();
  const input = view.container.querySelector("input[type=file]") as HTMLInputElement;
  await user.upload(
    input,
    backupFile({
      pantry: ["potato", "unicorn"],
      saved: ["11111111-1111-4111-8111-111111111111"],
      diet: "vegetarian",
      avoidAllergens: ["peanuts"],
    }),
  );

  expect(
    await within(region).findByText(
      "Adds 1 pantry item, 1 saved recipe, 1 allergy and a stricter diet.",
    ),
  ).toBeInTheDocument();
  expect(useDevice.getState().pantry).toEqual(["paneer"]);

  await user.click(within(region).getByRole("button", { name: "Restore" }));
  const state = useDevice.getState();
  expect(state.pantry).toEqual(["paneer", "potato"]);
  expect(state.saved).toEqual([matar, "11111111-1111-4111-8111-111111111111"]);
  expect(state.diet).toBe("vegetarian");
  expect(state.avoidAllergens).toEqual(["peanuts"]);
  expect(
    within(region).getByText("Restored. Nothing on this phone was removed."),
  ).toBeInTheDocument();
});

test("Cancel changes nothing, and a wrong file is refused plainly", async () => {
  const { user, view } = openCookbook();
  const region = await panel();
  const input = view.container.querySelector("input[type=file]") as HTMLInputElement;
  await user.upload(input, backupFile({ pantry: ["potato"] }));
  await user.click(await within(region).findByRole("button", { name: "Cancel" }));
  expect(useDevice.getState().pantry).toEqual(["paneer"]);

  await user.upload(
    input,
    new File(["hello"], "notes.json", { type: "application/json" }),
  );
  expect(
    await within(region).findByText("This file isn't a backup from this app."),
  ).toBeInTheDocument();
});

test("an iPhone home-screen app that opens empty offers to restore", async () => {
  useDevice.setState({ pantry: [], saved: [] });
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1",
  );
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) =>
      ({
        matches: query === "(display-mode: standalone)",
        media: query,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
      }) as unknown as MediaQueryList,
  );
  window.history.pushState({}, "", "/");
  render(<App />);
  const offer = await screen.findByRole("region", { name: "Moving from Safari?" });
  expect(
    within(offer).getByRole("button", { name: "Restore from backup" }),
  ).toBeEnabled();
  expect(
    within(offer).queryByRole("button", { name: "Back up" }),
  ).not.toBeInTheDocument();
});
