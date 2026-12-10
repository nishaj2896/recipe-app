import { create } from "zustand";
import { createJSONStorage, persist, type StateStorage } from "zustand/middleware";

import type { components } from "../api/schema";
import { createIdbStorage } from "./idbStorage";

export type Diet = components["schemas"]["Diet"];
export type Allergen = components["schemas"]["Allergen"];
export type Course = components["schemas"]["Course"];
export type Mood = components["schemas"]["Mood"];
export type Weather = components["schemas"]["Weather"];

/**
 * The mood screen's time choice (ADR-0012 rule 5): any time, at most 15, 30
 * or 60 minutes, or over an hour.
 */
export type TimeChoice = "any" | "15" | "30" | "60" | "over-60";

/** What the mood screen last dealt with; every part is optional. */
export interface MoodPicks {
  courses: Course[];
  time: TimeChoice;
  moods: Mood[];
  weather: Weather[];
}

/**
 * What this device remembers between visits (ADR-0006 rule 5). v1 has no
 * accounts, so this is the only copy: change the shape only with a version
 * bump and a migration.
 */
export interface DeviceData {
  /** Ingredient ids the user has, in the order they added them. */
  pantry: string[];
  /** Staple ids the user unticked: they're out of them right now. */
  outOfStaples: string[];
  /**
   * Recipe ids the user swiped right on, oldest first. Never pruned, and an id
   * is never in both lists: saving un-hides, and hiding a saved id does nothing.
   */
  saved: string[];
  /** Recipe ids the user swiped left on, oldest first: the newest 200 at most. */
  hidden: string[];
  /** The strictest diet a deck may deal, or null for any. */
  diet: Diet | null;
  /** Whether the deck deals only Jain recipes; set only with a veg diet. */
  jain: boolean;
  /** Allergens the deck never deals (ADR-0012 rule 4). */
  avoidAllergens: Allergen[];
  /** Ingredient ids the deck never deals, oldest first. */
  avoidIngredients: string[];
  /** Whether the food rules screen has been shown once, saved or skipped. */
  foodRulesSeen: boolean;
  /** The mood screen's last picks. */
  mood: MoodPicks;
  /** Whether the user has swiped once, so the first-run hint never shows again. */
  swipeHintSeen: boolean;
  /**
   * Whether the user has been told, before their first use of the mic, that
   * the browser sends what they say to its speech service.
   */
  voiceNoticeSeen: boolean;
  /** Whether the user said "Not now" to adding the app to their home screen. */
  installNudgeDismissed: boolean;
  /**
   * Whether cards and the recipe screen show calories (ADR-0020 rule 8). Off
   * hides calories only: protein, fibre, the rest and the badges stay.
   */
  showCalories: boolean;
  /** Whether the deck deals only recipes with the High protein badge (ADR-0020 rule 7). */
  highProteinOnly: boolean;
  /** Whether the deck deals only recipes with the High fibre badge. */
  highFibreOnly: boolean;
  /**
   * "No onion, garlic" in the food rules' Free from (ADR-0012 rule 15): no
   * onion, garlic or other allium, nor a ready-made item that carries them.
   */
  noOnionGarlic: boolean;
  /** "Lighter on carbs": under 30 g of carbohydrate a serving (rule 15). */
  lighterCarbsOnly: boolean;
  /** "Iron-rich" (ADR-0020 rule 9). */
  ironRichOnly: boolean;
  /** "Halal" under the diet (ADR-0012 rule 16): no pork, alcohol, gelatin or
   * animal rennet. */
  halal: boolean;
  /**
   * How many servings recipes open at, from the phone app's first-launch
   * setup (Stovekin ADR-0011); null keeps each recipe's own size. The web
   * app keeps it so a backup moves between the two; it doesn't use it yet.
   */
  cookingFor: number | null;
  /** The name the phone app's welcome greets; empty when not given. Never sent. */
  name: string;
}

/** The nutrition choices on the food rules screen, saved together. */
export type NutritionPrefs = Pick<
  DeviceData,
  | "showCalories"
  | "highProteinOnly"
  | "highFibreOnly"
  | "lighterCarbsOnly"
  | "ironRichOnly"
>;

/**
 * Where reading the saved data has got to. Until it is "ready" nothing is
 * written, so a failed read can never be followed by a write over the data
 * the app couldn't read.
 */
export type Hydration = "pending" | "ready" | "failed";

/** A saved recipe and its index in the saved list, oldest first. */
export interface SavedPlace {
  id: string;
  index: number;
}

interface DeviceActions {
  addToPantry: (ids: readonly string[]) => void;
  removeFromPantry: (id: string) => void;
  clearPantry: () => void;
  toggleStaple: (id: string) => void;
  saveRecipe: (id: string) => void;
  unsaveRecipe: (id: string) => void;
  clearSaved: () => void;
  /**
   * Undoes a removal: puts each removed recipe back where it was, keeping
   * anything saved since (in this tab or another).
   */
  restoreSaved: (removed: readonly SavedPlace[]) => void;
  hideRecipe: (id: string) => void;
  unhideRecipe: (id: string) => void;
  setFoodRules: (
    rules: Pick<DeviceData, "diet" | "jain" | "avoidAllergens" | "avoidIngredients"> &
      Partial<Pick<DeviceData, "noOnionGarlic" | "halal">>,
  ) => void;
  markFoodRulesSeen: () => void;
  setMood: (mood: MoodPicks) => void;
  markSwipeHintSeen: () => void;
  markVoiceNoticeSeen: () => void;
  dismissInstallNudge: () => void;
  /** Sets any of the nutrition choices, leaving the others as they are. */
  setNutritionPrefs: (prefs: Partial<NutritionPrefs>) => void;
}

export type DeviceState = DeviceData & DeviceActions & { hydration: Hydration };

export const DEVICE_STORE_NAME = "device";
export const DEVICE_STORE_VERSION = 11;
/** The most hidden ids the search API accepts (ADR-0006 rule 5). */
export const MAX_HIDDEN = 200;

export const noMood: MoodPicks = { courses: [], time: "any", moods: [], weather: [] };

export const emptyDevice: DeviceData = {
  pantry: [],
  outOfStaples: [],
  saved: [],
  hidden: [],
  diet: null,
  jain: false,
  avoidAllergens: [],
  avoidIngredients: [],
  foodRulesSeen: false,
  mood: noMood,
  swipeHintSeen: false,
  voiceNoticeSeen: false,
  installNudgeDismissed: false,
  showCalories: true,
  highProteinOnly: false,
  highFibreOnly: false,
  noOnionGarlic: false,
  lighterCarbsOnly: false,
  ironRichOnly: false,
  halal: false,
  cookingFor: null,
  name: "",
};

/** Moves an id to the end of a list, so the list stays oldest first. */
const toEnd = (list: readonly string[], id: string) => [
  ...list.filter((item) => item !== id),
  id,
];
const without = (list: readonly string[], id: string) =>
  list.filter((item) => item !== id);

/**
 * Upgrades data saved by an older version of the app. Each future version
 * adds a step here. A version it doesn't know (say, from a newer build after
 * a rollback) is refused, never guessed at: the store then stays read-only.
 */
export function migrateDevice(stored: unknown, version: number): DeviceData {
  if (version === DEVICE_STORE_VERSION) return stored as DeviceData;
  // v10 had no setup answers: recipes keep their own size, no name.
  if (version === 10) return { ...(stored as DeviceData), cookingFor: null, name: "" };
  // v9 had no Halal rule.
  if (version === 9)
    return migrateDevice({ ...(stored as DeviceData), halal: false }, 10);
  // v8 had no onion/garlic, carbs or iron rules: every recipe is dealt, as before.
  if (version === 8)
    return migrateDevice(
      {
        ...(stored as DeviceData),
        noOnionGarlic: false,
        lighterCarbsOnly: false,
        ironRichOnly: false,
      },
      9,
    );
  // v7 had no badge filters either.
  if (version === 7)
    return migrateDevice(
      { ...(stored as DeviceData), highProteinOnly: false, highFibreOnly: false },
      8,
    );
  // v6 had no nutrition: calories show until the user turns them off.
  if (version === 6)
    return migrateDevice({ ...(stored as DeviceData), showCalories: true }, 7);
  // v5 had a time limit in minutes and no food rules. 15 and 30 keep their
  // value, 45 and 60 become "1 hr" (ADR-0012 rule 12). The food rules screen
  // is new to everyone, so it opens once.
  if (version === 5) {
    const { maxTotalMinutes, ...v5 } = stored as Omit<DeviceData, "jain"> & {
      maxTotalMinutes: number | null;
    };
    return migrateDevice(
      {
        ...v5,
        jain: false,
        avoidAllergens: [],
        avoidIngredients: [],
        foodRulesSeen: false,
        mood: { ...noMood, time: timeFromMinutes(maxTotalMinutes) },
        showCalories: true,
        highProteinOnly: false,
        highFibreOnly: false,
        noOnionGarlic: false,
        lighterCarbsOnly: false,
        ironRichOnly: false,
      },
      9,
    );
  }
  // v4 had no install nudge.
  if (version === 4)
    return migrateDevice({ ...(stored as object), installNudgeDismissed: false }, 5);
  // v3 had no voice add, so nobody has seen its notice.
  if (version === 3)
    return migrateDevice({ ...(stored as DeviceData), voiceNoticeSeen: false }, 4);
  // v2 had no filters and no hint. Someone with saves has clearly swiped.
  if (version === 2) {
    const v2 = stored as Pick<DeviceData, "saved" | "hidden">;
    return migrateDevice(
      {
        ...v2,
        diet: null,
        maxTotalMinutes: null,
        swipeHintSeen: v2.saved.length > 0 || v2.hidden.length > 0,
      },
      3,
    );
  }
  // v1 had no recipes yet.
  if (version === 1)
    return migrateDevice({ ...(stored as object), saved: [], hidden: [] }, 2);
  throw new Error(`no migration from device store version ${String(version)}`);
}

/** A v5 time limit as a time choice; 45 had no choice of its own. */
function timeFromMinutes(minutes: number | null): TimeChoice {
  if (minutes === null) return "any";
  if (minutes <= 15) return "15";
  if (minutes <= 30) return "30";
  return "60";
}

/**
 * Passes writes through only once the saved data has been read successfully.
 * zustand's persist writes on every change even after a failed read, which
 * would replace data it couldn't read with an empty state.
 */
export function writeAfterRead(
  storage: StateStorage,
  canWrite: () => boolean,
): StateStorage {
  return {
    getItem: (name) => storage.getItem(name),
    setItem: (name, value) => (canWrite() ? storage.setItem(name, value) : undefined),
    removeItem: (name) => (canWrite() ? storage.removeItem(name) : undefined),
  };
}

/**
 * Tells the app's other tabs when this one has written, so they re-read
 * instead of later writing their stale copy over it (issue #44).
 *
 * A write that wouldn't change what's stored is skipped, and so is its
 * message: re-reading sets state, which would otherwise write, which would
 * wake the other tab, and so on forever.
 */
export function announceWrites(
  storage: StateStorage,
  announce: () => void,
): StateStorage {
  let known: string | null = null;
  return {
    getItem: async (name) => {
      known = await storage.getItem(name);
      return known;
    },
    setItem: async (name, value) => {
      if (value === known) return;
      known = value;
      await storage.setItem(name, value);
      announce();
    },
    removeItem: async (name) => {
      known = null;
      await storage.removeItem(name);
      announce();
    },
  };
}

let channel =
  "BroadcastChannel" in globalThis ? new BroadcastChannel("recipe-app:device") : null;

let readSucceeded = false;

export const useDevice = create<DeviceState>()(
  persist(
    (set, get) => ({
      ...emptyDevice,
      hydration: "pending",
      addToPantry: (ids) => {
        set((state) => {
          const pantry = [...new Set([...state.pantry, ...ids])];
          // Adding a staple says the cook has it, so it's no longer run out.
          const outOfStaples = state.outOfStaples.filter((id) => !ids.includes(id));
          if (
            pantry.length === state.pantry.length &&
            outOfStaples.length === state.outOfStaples.length
          )
            return state;
          return { pantry, outOfStaples };
        });
      },
      removeFromPantry: (id) => {
        set((state) => ({ pantry: state.pantry.filter((item) => item !== id) }));
      },
      clearPantry: () => {
        set({ pantry: [] });
      },
      toggleStaple: (id) => {
        set((state) =>
          state.outOfStaples.includes(id)
            ? { outOfStaples: state.outOfStaples.filter((item) => item !== id) }
            : {
                outOfStaples: [...state.outOfStaples, id],
                // Run out means not in the pantry either: the two never disagree.
                pantry: state.pantry.filter((item) => item !== id),
              },
        );
      },
      saveRecipe: (id) => {
        // The first save asks the browser to keep this site's storage
        // (ADR-0006 rule 5); browsers without the API just carry on.
        if (get().saved.length === 0)
          void (navigator.storage as StorageManager | undefined)?.persist();
        set((state) => ({
          saved: toEnd(state.saved, id),
          hidden: without(state.hidden, id),
        }));
      },
      unsaveRecipe: (id) => {
        set((state) => ({ saved: without(state.saved, id) }));
      },
      clearSaved: () => {
        set({ saved: [] });
      },
      restoreSaved: (removed) => {
        set((state) => {
          const saved = [...state.saved];
          const back = [...removed]
            .sort((a, b) => a.index - b.index)
            .filter(({ id }) => !saved.includes(id));
          for (const { id, index } of back)
            saved.splice(Math.min(index, saved.length), 0, id);
          const ids = new Set(back.map(({ id }) => id));
          // A recipe saved again is no longer skipped.
          return { saved, hidden: state.hidden.filter((id) => !ids.has(id)) };
        });
      },
      hideRecipe: (id) => {
        set((state) =>
          // A save is never undone by accident (ADR-0006 rule 5): only
          // unsaving removes it.
          state.saved.includes(id)
            ? state
            : // The oldest hide falls off past the API's limit.
              { hidden: toEnd(state.hidden, id).slice(-MAX_HIDDEN) },
        );
      },
      unhideRecipe: (id) => {
        set((state) => ({ hidden: without(state.hidden, id) }));
      },
      setFoodRules: ({
        diet,
        jain,
        avoidAllergens,
        avoidIngredients,
        noOnionGarlic,
        halal,
      }) => {
        set((state) => ({
          diet,
          jain,
          avoidAllergens,
          avoidIngredients,
          // Left as it is when a caller doesn't say.
          noOnionGarlic: noOnionGarlic ?? state.noOnionGarlic,
          halal: halal ?? state.halal,
          foodRulesSeen: true,
        }));
      },
      markFoodRulesSeen: () => {
        set((state) => (state.foodRulesSeen ? state : { foodRulesSeen: true }));
      },
      setMood: (mood) => {
        set({ mood });
      },
      markSwipeHintSeen: () => {
        set((state) => (state.swipeHintSeen ? state : { swipeHintSeen: true }));
      },
      markVoiceNoticeSeen: () => {
        set((state) => (state.voiceNoticeSeen ? state : { voiceNoticeSeen: true }));
      },
      dismissInstallNudge: () => {
        set({ installNudgeDismissed: true });
      },
      setNutritionPrefs: (prefs) => {
        set(prefs);
      },
    }),
    {
      name: DEVICE_STORE_NAME,
      version: DEVICE_STORE_VERSION,
      storage: createJSONStorage(() =>
        writeAfterRead(
          announceWrites(createIdbStorage(), () => {
            channel?.postMessage("written");
          }),
          () => readSucceeded,
        ),
      ),
      partialize: ({
        pantry,
        outOfStaples,
        saved,
        hidden,
        diet,
        jain,
        avoidAllergens,
        avoidIngredients,
        foodRulesSeen,
        mood,
        swipeHintSeen,
        voiceNoticeSeen,
        installNudgeDismissed,
        showCalories,
        highProteinOnly,
        highFibreOnly,
        noOnionGarlic,
        lighterCarbsOnly,
        ironRichOnly,
        halal,
        cookingFor,
        name,
      }): DeviceData => ({
        pantry,
        outOfStaples,
        saved,
        hidden,
        diet,
        jain,
        avoidAllergens,
        avoidIngredients,
        foodRulesSeen,
        mood,
        swipeHintSeen,
        voiceNoticeSeen,
        installNudgeDismissed,
        showCalories,
        highProteinOnly,
        highFibreOnly,
        noOnionGarlic,
        lighterCarbsOnly,
        ironRichOnly,
        halal,
        cookingFor,
        name,
      }),
      migrate: migrateDevice,
      onRehydrateStorage: () => (_state, error) => {
        readSucceeded = error === undefined;
        useDevice.setState({ hydration: readSucceeded ? "ready" : "failed" });
      },
    },
  ),
);

// Another tab wrote: take its copy. Two tabs acting in the same instant can
// still race, and the later write wins; with one person on one phone that's
// rare, and accounts in v2 replace this.
function onOtherTabWrite() {
  void useDevice.persist.rehydrate();
}
channel?.addEventListener("message", onOtherTabWrite);

/** Stops listening to other tabs. Tests call it, so old stores stop re-reading. */
export function stopSync(): void {
  channel?.close();
  // A write still in flight then announces nothing, rather than posting on a
  // closed channel, which throws.
  channel = null;
}
