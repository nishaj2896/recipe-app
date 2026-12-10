import { IDBFactory } from "fake-indexeddb";

import { createIdbStorage } from "./idbStorage";

import type { DeviceData } from "./device";

type DeviceModule = typeof import("./device");

/**
 * A fresh store on a fresh IndexedDB, optionally seeded with a saved blob,
 * as the app sees it on a cold start.
 */
async function coldStart(
  saved?: string,
  // Pass another tab's factory to open the same database in a second tab.
  factory = new IDBFactory(),
): Promise<{
  device: DeviceModule;
  stored: () => Promise<string | null>;
}> {
  const storage = createIdbStorage(factory);
  if (saved !== undefined) await storage.setItem("device", saved);
  vi.stubGlobal("indexedDB", factory);
  tabs.push(factory);
  vi.resetModules();
  const device = await import("./device");
  loaded.push(device);
  await vi.waitFor(() => {
    expect(device.useDevice.getState().hydration).not.toBe("pending");
  });
  return {
    device,
    stored: async () => {
      // Let the store's own write land first.
      await new Promise((resolve) => setTimeout(resolve, 20));
      return storage.getItem("device");
    },
  };
}

const tabs: IDBFactory[] = [];
const loaded: DeviceModule[] = [];

afterEach(() => {
  vi.unstubAllGlobals();
  tabs.length = 0;
  // Each test's stores stop listening, so they can't re-read in later tests.
  for (const device of loaded.splice(0)) device.stopSync();
});

const v1 = (pantry: string[], outOfStaples: string[] = []) =>
  JSON.stringify({ state: { pantry, outOfStaples }, version: 1 });

const v2 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    state: { pantry: [], outOfStaples: [], saved: [], hidden: [], ...data },
    version: 2,
  });

const v3 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    state: {
      pantry: [],
      outOfStaples: [],
      saved: [],
      hidden: [],
      diet: null,
      maxTotalMinutes: null,
      swipeHintSeen: false,
      ...data,
    },
    version: 3,
  });

const v4 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    state: {
      pantry: [],
      outOfStaples: [],
      saved: [],
      hidden: [],
      diet: null,
      maxTotalMinutes: null,
      swipeHintSeen: false,
      voiceNoticeSeen: false,
      ...data,
    },
    version: 4,
  });

type V5 = Omit<
  DeviceData,
  "jain" | "avoidAllergens" | "avoidIngredients" | "foodRulesSeen" | "mood"
> & { maxTotalMinutes: number | null };

const v5 = (data: Partial<V5>) =>
  JSON.stringify({
    state: {
      pantry: [],
      outOfStaples: [],
      saved: [],
      hidden: [],
      diet: null,
      maxTotalMinutes: null,
      swipeHintSeen: false,
      voiceNoticeSeen: false,
      installNudgeDismissed: false,
      ...data,
    },
    version: 5,
  });

const v6 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    state: {
      pantry: [],
      outOfStaples: [],
      saved: [],
      hidden: [],
      diet: null,
      jain: false,
      avoidAllergens: [],
      avoidIngredients: [],
      foodRulesSeen: false,
      mood: { courses: [], time: "any", moods: [], weather: [] },
      swipeHintSeen: false,
      voiceNoticeSeen: false,
      installNudgeDismissed: false,
      ...data,
    },
    version: 6,
  });

const v8 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    ...(JSON.parse(
      v6({ showCalories: true, highProteinOnly: false, highFibreOnly: false, ...data }),
    ) as object),
    version: 8,
  });

const v9 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    ...(JSON.parse(
      v8({ noOnionGarlic: false, lighterCarbsOnly: false, ironRichOnly: false, ...data }),
    ) as object),
    version: 9,
  });

const v10 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    ...(JSON.parse(v9({ halal: false, ...data })) as object),
    version: 10,
  });

const v11 = (data: Partial<DeviceData>) =>
  JSON.stringify({
    ...(JSON.parse(v10({ cookingFor: null, name: "", ...data })) as object),
    version: 11,
  });

test("a first visit starts empty and saves what the user adds", async () => {
  const { device, stored } = await coldStart();
  const { useDevice } = device;
  expect(useDevice.getState().hydration).toBe("ready");

  useDevice.getState().addToPantry(["milk"]);

  expect(await stored()).toBe(v11({ pantry: ["milk"] }));
});

test("a return visit gets back what was saved", async () => {
  const saved = {
    pantry: ["milk", "egg"],
    outOfStaples: ["salt"],
    saved: ["r1"],
    hidden: ["r2"],
    diet: "vegetarian" as const,
    jain: true,
    avoidAllergens: ["peanuts" as const],
    avoidIngredients: ["coconut"],
    foodRulesSeen: true,
    mood: {
      courses: ["mains" as const],
      time: "30" as const,
      moods: ["spicy" as const],
      weather: ["warming" as const],
    },
    swipeHintSeen: true,
    voiceNoticeSeen: true,
    installNudgeDismissed: true,
  };
  const { device } = await coldStart(v6(saved));

  expect(device.useDevice.getState()).toMatchObject({ hydration: "ready", ...saved });
});

test("v6 data is upgraded with calories shown and no badge filters", async () => {
  const { device, stored } = await coldStart(v6({ pantry: ["milk"] }));
  const { useDevice } = device;
  expect(useDevice.getState()).toMatchObject({
    pantry: ["milk"],
    showCalories: true,
    highProteinOnly: false,
    highFibreOnly: false,
  });

  useDevice.getState().setNutritionPrefs({
    showCalories: false,
    highProteinOnly: true,
    highFibreOnly: false,
  });

  expect(await stored()).toBe(
    v11({ pantry: ["milk"], showCalories: false, highProteinOnly: true }),
  );
});

test("v8 data is upgraded with no onion/garlic, carbs or iron rules", async () => {
  const { device, stored } = await coldStart(
    v8({ pantry: ["milk"], highFibreOnly: true }),
  );
  const { useDevice } = device;
  expect(useDevice.getState()).toMatchObject({
    highFibreOnly: true,
    noOnionGarlic: false,
    lighterCarbsOnly: false,
    ironRichOnly: false,
  });

  useDevice.getState().setNutritionPrefs({ ironRichOnly: true });
  useDevice.getState().setFoodRules({
    diet: null,
    jain: false,
    avoidAllergens: [],
    avoidIngredients: [],
    noOnionGarlic: true,
  });

  expect(await stored()).toBe(
    v11({
      pantry: ["milk"],
      highFibreOnly: true,
      ironRichOnly: true,
      noOnionGarlic: true,
      foodRulesSeen: true,
    }),
  );
});

test("v9 data is upgraded with Halal off, and a save without it keeps it", async () => {
  const { device, stored } = await coldStart(v9({ pantry: ["milk"] }));
  expect(device.useDevice.getState().halal).toBe(false);
  device.useDevice.getState().setFoodRules({
    diet: null,
    jain: false,
    avoidAllergens: [],
    avoidIngredients: [],
    halal: true,
  });
  device.useDevice.getState().setFoodRules({
    diet: "vegan",
    jain: false,
    avoidAllergens: [],
    avoidIngredients: [],
  });
  expect(device.useDevice.getState().halal).toBe(true);
  expect(await stored()).toBe(
    v11({ pantry: ["milk"], diet: "vegan", halal: true, foodRulesSeen: true }),
  );
});

test("v10 data is upgraded with no servings and no name, and a phone's answers come back", async () => {
  const upgraded = await coldStart(v10({ pantry: ["milk"] }));
  expect(upgraded.device.useDevice.getState()).toMatchObject({
    cookingFor: null,
    name: "",
  });
  upgraded.device.useDevice.getState().addToPantry(["egg"]);
  expect(await upgraded.stored()).toBe(v11({ pantry: ["milk", "egg"] }));

  const fromPhone = await coldStart(v11({ cookingFor: 4, name: "Asha" }));
  expect(fromPhone.device.useDevice.getState()).toMatchObject({
    cookingFor: 4,
    name: "Asha",
  });
});

test("food rules saved without the onion/garlic choice keep it", async () => {
  const { device } = await coldStart(v9({ noOnionGarlic: true }));
  device.useDevice.getState().setFoodRules({
    diet: "vegan",
    jain: false,
    avoidAllergens: [],
    avoidIngredients: [],
  });
  expect(device.useDevice.getState().noOnionGarlic).toBe(true);
});

test("data saved before recipes existed (v1) is upgraded, not lost", async () => {
  const { device, stored } = await coldStart(v1(["milk", "egg"], ["salt"]));
  const { useDevice } = device;

  expect(useDevice.getState()).toMatchObject({
    hydration: "ready",
    pantry: ["milk", "egg"],
    outOfStaples: ["salt"],
    saved: [],
    hidden: [],
  });

  useDevice.getState().saveRecipe("r1");

  expect(await stored()).toBe(
    v11({
      pantry: ["milk", "egg"],
      outOfStaples: ["salt"],
      saved: ["r1"],
      swipeHintSeen: false,
    }),
  );
});

test.each([
  ["nothing swiped yet still gets the hint", {}, false],
  ["a save means the user has swiped", { saved: ["r1"] }, true],
  ["so does a skip", { hidden: ["r2"] }, true],
])("data saved before filters (v2) is upgraded: %s", async (_case, data, seen) => {
  const { device } = await coldStart(v2({ pantry: ["milk"], ...data }));

  expect(device.useDevice.getState()).toMatchObject({
    hydration: "ready",
    pantry: ["milk"],
    ...data,
    diet: null,
    mood: { courses: [], time: "any", moods: [], weather: [] },
    swipeHintSeen: seen,
    voiceNoticeSeen: false,
  });
});

test("data saved before voice add (v3) is upgraded: nobody has seen its notice", async () => {
  const { device } = await coldStart(
    v3({ pantry: ["milk"], diet: "vegan", swipeHintSeen: true }),
  );

  expect(device.useDevice.getState()).toMatchObject({
    hydration: "ready",
    pantry: ["milk"],
    diet: "vegan",
    swipeHintSeen: true,
    voiceNoticeSeen: false,
    installNudgeDismissed: false,
  });
});

test("data saved before the install nudge (v4) is upgraded", async () => {
  const { device } = await coldStart(v4({ saved: ["r1"], voiceNoticeSeen: true }));

  expect(device.useDevice.getState()).toMatchObject({
    hydration: "ready",
    saved: ["r1"],
    voiceNoticeSeen: true,
    installNudgeDismissed: false,
  });
});

test.each([
  [null, "any"],
  [15, "15"],
  [30, "30"],
  [45, "60"],
  [60, "60"],
] as const)(
  "data saved before food rules (v5) is upgraded: a %s minute limit becomes %s",
  async (maxTotalMinutes, time) => {
    const { device } = await coldStart(
      v5({ pantry: ["milk"], diet: "vegan", maxTotalMinutes, swipeHintSeen: true }),
    );

    const state = device.useDevice.getState();
    expect(state).toMatchObject({
      hydration: "ready",
      pantry: ["milk"],
      diet: "vegan",
      jain: false,
      avoidAllergens: [],
      avoidIngredients: [],
      // The food rules screen is new to everyone: it opens once.
      foodRulesSeen: false,
      mood: { courses: [], time, moods: [], weather: [] },
      swipeHintSeen: true,
    });
    expect(state).not.toHaveProperty("maxTotalMinutes");
  },
);

test.each([
  [
    "from a newer version of the app",
    JSON.stringify({
      state: { pantry: ["milk"], saved: ["r1"], lists: [] },
      version: 12,
    }),
  ],
  ["that isn't valid JSON", "{not json"],
])("data %s is never written over", async (_case, saved) => {
  const { device, stored } = await coldStart(saved);
  const { useDevice } = device;
  expect(useDevice.getState().hydration).toBe("failed");

  useDevice.getState().addToPantry(["potato"]);
  useDevice.getState().toggleStaple("salt");

  // The app still works for this visit, in memory...
  expect(useDevice.getState().pantry).toEqual(["potato"]);
  // ...but the data it couldn't read is exactly as it was.
  expect(await stored()).toBe(saved);
});

describe("actions", () => {
  let useDevice: DeviceModule["useDevice"];

  beforeEach(async () => {
    ({ useDevice } = (await coldStart()).device);
  });

  test("adding keeps the order the user added things in and skips repeats", () => {
    useDevice.getState().addToPantry(["milk", "egg"]);
    useDevice.getState().addToPantry(["egg", "potato"]);

    expect(useDevice.getState().pantry).toEqual(["milk", "egg", "potato"]);
  });

  test("removing and clearing the pantry", () => {
    useDevice.getState().addToPantry(["milk", "egg"]);
    useDevice.getState().removeFromPantry("milk");
    expect(useDevice.getState().pantry).toEqual(["egg"]);

    useDevice.getState().clearPantry();
    expect(useDevice.getState().pantry).toEqual([]);
  });

  test("saving and hiding keep the newest last, without repeats", () => {
    useDevice.getState().saveRecipe("r1");
    useDevice.getState().saveRecipe("r2");
    useDevice.getState().saveRecipe("r1");
    useDevice.getState().hideRecipe("r3");
    useDevice.getState().hideRecipe("r4");

    expect(useDevice.getState()).toMatchObject({
      saved: ["r2", "r1"],
      hidden: ["r3", "r4"],
    });

    useDevice.getState().unsaveRecipe("r2");
    useDevice.getState().unhideRecipe("r3");
    expect(useDevice.getState()).toMatchObject({ saved: ["r1"], hidden: ["r4"] });
  });

  test("undoing a removal puts recipes back in place and keeps newer saves", () => {
    for (const id of ["r1", "r2", "r3"]) useDevice.getState().saveRecipe(id);
    useDevice.getState().unsaveRecipe("r2");
    // Saved after the removal, here or in another tab.
    useDevice.getState().saveRecipe("r4");

    useDevice.getState().restoreSaved([{ id: "r2", index: 1 }]);
    expect(useDevice.getState().saved).toEqual(["r1", "r2", "r3", "r4"]);

    useDevice.getState().clearSaved();
    useDevice.getState().saveRecipe("r5");
    useDevice.getState().restoreSaved([
      { id: "r3", index: 2 },
      { id: "r1", index: 0 },
      { id: "r2", index: 1 },
      { id: "r4", index: 3 },
      // Saved again since: not duplicated.
      { id: "r5", index: 4 },
    ]);
    expect(useDevice.getState().saved).toEqual(["r1", "r2", "r3", "r4", "r5"]);
  });

  test("saving a hidden recipe un-hides it", () => {
    useDevice.getState().hideRecipe("r1");
    useDevice.getState().saveRecipe("r1");

    expect(useDevice.getState()).toMatchObject({ saved: ["r1"], hidden: [] });
  });

  test("hiding a saved recipe never loses the save", () => {
    useDevice.getState().saveRecipe("r1");
    useDevice.getState().hideRecipe("r1");

    expect(useDevice.getState()).toMatchObject({ saved: ["r1"], hidden: [] });
  });

  test("past the API's limit the oldest hide is dropped", async () => {
    const { MAX_HIDDEN } = await import("./device");
    for (let index = 0; index <= MAX_HIDDEN; index++) {
      useDevice.getState().hideRecipe(`r${String(index)}`);
    }

    const { hidden } = useDevice.getState();
    expect(hidden).toHaveLength(MAX_HIDDEN);
    expect(hidden[0]).toBe("r1");
    expect(hidden.at(-1)).toBe(`r${String(MAX_HIDDEN)}`);
  });

  test("the first save asks the browser to keep this site's data", () => {
    const persist = vi.fn(() => Promise.resolve(true));
    vi.stubGlobal("navigator", { storage: { persist } });

    useDevice.getState().saveRecipe("r1");
    useDevice.getState().saveRecipe("r2");

    expect(persist).toHaveBeenCalledTimes(1);
  });

  test("saving food rules remembers them and marks the screen seen", () => {
    const rules = {
      diet: "vegetarian" as const,
      jain: true,
      avoidAllergens: ["gluten" as const],
      avoidIngredients: ["mushroom"],
    };
    useDevice.getState().setFoodRules(rules);
    expect(useDevice.getState()).toMatchObject({ ...rules, foodRulesSeen: true });
  });

  test("skipping the food rules marks the screen seen and changes nothing", () => {
    useDevice.getState().markFoodRulesSeen();
    expect(useDevice.getState()).toMatchObject({
      diet: null,
      avoidAllergens: [],
      foodRulesSeen: true,
    });
  });

  test("the mood picks are remembered for the next deck", () => {
    const mood = {
      courses: ["snacks-starters" as const],
      time: "over-60" as const,
      moods: [],
      weather: ["rainy-day-cosy" as const],
    };
    useDevice.getState().setMood(mood);
    expect(useDevice.getState().mood).toEqual(mood);
  });

  test("the swipe hint, once seen, stays seen", () => {
    expect(useDevice.getState().swipeHintSeen).toBe(false);
    useDevice.getState().markSwipeHintSeen();
    useDevice.getState().markSwipeHintSeen();
    expect(useDevice.getState().swipeHintSeen).toBe(true);
  });

  test("toggling a staple marks it out of stock, then back in", () => {
    useDevice.getState().toggleStaple("salt");
    expect(useDevice.getState().outOfStaples).toEqual(["salt"]);

    useDevice.getState().toggleStaple("salt");
    expect(useDevice.getState().outOfStaples).toEqual([]);
  });

  test("a staple is never both in the pantry and run out", () => {
    useDevice.getState().toggleStaple("onion");
    useDevice.getState().addToPantry(["onion", "potato"]);
    expect(useDevice.getState().outOfStaples).toEqual([]);
    expect(useDevice.getState().pantry).toEqual(["onion", "potato"]);

    useDevice.getState().toggleStaple("onion");
    expect(useDevice.getState().outOfStaples).toEqual(["onion"]);
    expect(useDevice.getState().pantry).toEqual(["potato"]);
  });
});

describe("two tabs", () => {
  test("each tab picks up what the other saved, so neither writes over it", async () => {
    const first = await coldStart();
    const second = await coldStart(undefined, tabs[0]);
    const a = first.device.useDevice;
    const b = second.device.useDevice;

    a.getState().addToPantry(["milk"]);
    await vi.waitFor(() => {
      expect(b.getState().pantry).toEqual(["milk"]);
    });

    b.getState().saveRecipe("r1");
    await vi.waitFor(() => {
      expect(a.getState().saved).toEqual(["r1"]);
    });

    a.getState().addToPantry(["egg"]);

    expect(await second.stored()).toBe(v11({ pantry: ["milk", "egg"], saved: ["r1"] }));
  });
});

describe("two tabs, undo", () => {
  test("an undo in one tab keeps what the other tab saved meanwhile", async () => {
    const first = await coldStart();
    const second = await coldStart(undefined, tabs[0]);
    const a = first.device.useDevice;
    const b = second.device.useDevice;

    a.getState().saveRecipe("r1");
    a.getState().saveRecipe("r2");
    a.getState().unsaveRecipe("r1");
    await vi.waitFor(() => {
      expect(b.getState().saved).toEqual(["r2"]);
    });
    b.getState().saveRecipe("r3");
    await vi.waitFor(() => {
      expect(a.getState().saved).toEqual(["r2", "r3"]);
    });

    a.getState().restoreSaved([{ id: "r1", index: 0 }]);
    await vi.waitFor(() => {
      expect(b.getState().saved).toEqual(["r1", "r2", "r3"]);
    });
  });
});

describe("announceWrites", () => {
  test("announces real changes and skips writes of what's already stored", async () => {
    const { announceWrites } = await import("./device");
    const memory = new Map<string, string>([["device", "a"]]);
    const announce = vi.fn();
    const storage = announceWrites(
      {
        getItem: (name) => memory.get(name) ?? null,
        setItem: (name, value) => {
          memory.set(name, value);
        },
        removeItem: (name) => {
          memory.delete(name);
        },
      },
      announce,
    );

    await storage.getItem("device");
    await storage.setItem("device", "a");
    expect(announce).not.toHaveBeenCalled();

    await storage.setItem("device", "b");
    expect(announce).toHaveBeenCalledTimes(1);
    expect(memory.get("device")).toBe("b");
  });
});
