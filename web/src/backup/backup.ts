import { ALLERGENS } from "../rules/labels";
import { type Allergen, type DeviceData, type Diet, MAX_HIDDEN } from "../store/device";

/**
 * What a backup file holds (ADR-0016 rule 6): what would hurt to lose.
 * ADR-0018 rule 7 adds an optional `useSoon` list to version 1 with the
 * use-it-up stars; files without it stay valid. ADR-0012 rule 15 adds an
 * optional `noOnionGarlic` the same way: like the other food rules, it
 * decides what the deck hides. Older files read as off. Rule 16 adds an
 * optional `halal` the same way.
 */
export type BackupData = Partial<Pick<DeviceData, "noOnionGarlic" | "halal">> &
  Pick<
    DeviceData,
    | "pantry"
    | "outOfStaples"
    | "saved"
    | "hidden"
    | "diet"
    | "jain"
    | "avoidAllergens"
    | "avoidIngredients"
  >;

export const BACKUP_FORMAT = "recipe-app-backup";
export const BACKUP_VERSION = 1;
/** The largest file restore reads (ADR-0016 rule 7). */
export const MAX_BACKUP_BYTES = 1024 * 1024;

export interface BackupFile {
  format: typeof BACKUP_FORMAT;
  version: typeof BACKUP_VERSION;
  exported_at: string;
  data: BackupData;
}

export function makeBackup(device: BackupData, now: Date): BackupFile {
  return {
    format: BACKUP_FORMAT,
    version: BACKUP_VERSION,
    exported_at: now.toISOString().replace(/\.\d{3}Z$/, "Z"),
    data: {
      pantry: [...device.pantry],
      outOfStaples: [...device.outOfStaples],
      saved: [...device.saved],
      hidden: [...device.hidden],
      diet: device.diet,
      jain: device.jain,
      avoidAllergens: [...device.avoidAllergens],
      avoidIngredients: [...device.avoidIngredients],
      noOnionGarlic: device.noOnionGarlic ?? false,
      halal: device.halal ?? false,
    },
  };
}

/** `recipe-app-backup-2026-12-02.json`, by the phone's own date. */
export function backupFileName(now: Date): string {
  const two = (n: number) => String(n).padStart(2, "0");
  const day = `${String(now.getFullYear())}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
  return `recipe-app-backup-${day}.json`;
}

const DIETS: readonly Diet[] = ["non_veg", "egg", "vegetarian", "vegan"];

/** What restore needs to know about the catalog: which ids are real. */
export interface KnownIds {
  ingredients: ReadonlySet<string>;
  staples: ReadonlySet<string>;
}

export type Parsed = { ok: true; data: BackupData } | { ok: false; reason: string };

const NOT_A_BACKUP = "This file isn't a backup from this app.";
const DAMAGED = "This backup is damaged, so nothing was restored.";

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const isStrings = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every((item) => typeof item === "string");
const unique = (list: readonly string[]) => [...new Set(list)];

/**
 * Reads a backup file's text (ADR-0016 rule 7). A file whose format, version
 * or field types are wrong is refused with one plain sentence. Ingredient and
 * staple ids the catalog doesn't have are dropped; recipe ids are kept, since
 * a recipe the deck no longer has is simply never shown.
 */
export function parseBackup(text: string, known: KnownIds): Parsed {
  let file: unknown;
  try {
    file = JSON.parse(text);
  } catch {
    return { ok: false, reason: NOT_A_BACKUP };
  }
  if (!isRecord(file) || file.format !== BACKUP_FORMAT)
    return { ok: false, reason: NOT_A_BACKUP };
  if (file.version !== BACKUP_VERSION)
    return {
      ok: false,
      reason:
        "This backup is from a newer version of the app. Update the app, then try again.",
    };
  const data = file.data;
  if (!isRecord(data)) return { ok: false, reason: DAMAGED };
  const {
    pantry,
    outOfStaples,
    saved,
    hidden,
    diet,
    jain,
    avoidAllergens,
    avoidIngredients,
    noOnionGarlic,
    halal,
  } = data;
  if (
    !isStrings(pantry) ||
    !isStrings(outOfStaples) ||
    !isStrings(saved) ||
    !isStrings(hidden) ||
    !(diet === null || DIETS.includes(diet as Diet)) ||
    typeof jain !== "boolean" ||
    !isStrings(avoidAllergens) ||
    !avoidAllergens.every((item) => item in ALLERGENS) ||
    !isStrings(avoidIngredients) ||
    !(noOnionGarlic === undefined || typeof noOnionGarlic === "boolean") ||
    !(halal === undefined || typeof halal === "boolean")
  )
    return { ok: false, reason: DAMAGED };
  const savedIds = unique(saved);
  return {
    ok: true,
    data: {
      pantry: unique(pantry).filter((id) => known.ingredients.has(id)),
      outOfStaples: unique(outOfStaples).filter((id) => known.staples.has(id)),
      saved: savedIds,
      hidden: unique(hidden).filter((id) => !savedIds.includes(id)),
      diet: diet as Diet | null,
      jain,
      avoidAllergens: unique(avoidAllergens) as Allergen[],
      avoidIngredients: unique(avoidIngredients).filter((id) =>
        known.ingredients.has(id),
      ),
      noOnionGarlic: noOnionGarlic ?? false,
      halal: halal ?? false,
    },
  };
}

/** The device's own items first, then the backup's new ones. */
const combine = <T>(mine: readonly T[], theirs: readonly T[]): T[] => [
  ...mine,
  ...theirs.filter((item) => !mine.includes(item)),
];

/** The stricter of two diets: null (any) is the loosest. */
function stricter(a: Diet | null, b: Diet | null): Diet | null {
  const rank = (diet: Diet | null) => (diet === null ? -1 : DIETS.indexOf(diet));
  return rank(b) > rank(a) ? b : a;
}

/**
 * Restore merges and never deletes (ADR-0016 rule 7, plan decision D11). A
 * recipe saved in either copy ends up saved, even if the other hid it.
 */
export function mergeBackup(device: BackupData, backup: BackupData): BackupData {
  const saved = combine(device.saved, backup.saved);
  const savedSet = new Set(saved);
  return {
    pantry: combine(device.pantry, backup.pantry),
    outOfStaples: combine(device.outOfStaples, backup.outOfStaples),
    saved,
    // Oldest first, so the backup's skips go first and the device's own,
    // the most recent, survive the cap.
    hidden: combine(backup.hidden, device.hidden)
      .filter((id) => !savedSet.has(id))
      .slice(-MAX_HIDDEN),
    diet: stricter(device.diet, backup.diet),
    jain: device.jain || backup.jain,
    avoidAllergens: combine(device.avoidAllergens, backup.avoidAllergens),
    avoidIngredients: combine(device.avoidIngredients, backup.avoidIngredients),
    noOnionGarlic: (device.noOnionGarlic ?? false) || (backup.noOnionGarlic ?? false),
    halal: (device.halal ?? false) || (backup.halal ?? false),
  };
}

const count = (n: number, one: string, many: string) =>
  `${String(n)} ${n === 1 ? one : many}`;

/**
 * What a restore will add, for the confirm step: "Adds 12 pantry items, 5
 * saved recipes and 2 allergies." Null when it would change nothing.
 */
export function describeMerge(device: BackupData, merged: BackupData): string | null {
  const added = (key: keyof BackupData) => {
    const before = device[key];
    const after = merged[key];
    return Array.isArray(before) && Array.isArray(after)
      ? after.filter((item) => !(before as unknown[]).includes(item)).length
      : 0;
  };
  const parts = [
    added("pantry") && count(added("pantry"), "pantry item", "pantry items"),
    added("saved") && count(added("saved"), "saved recipe", "saved recipes"),
    added("outOfStaples") &&
      count(added("outOfStaples"), "staple you're out of", "staples you're out of"),
    added("avoidAllergens") && count(added("avoidAllergens"), "allergy", "allergies"),
    added("avoidIngredients") &&
      count(added("avoidIngredients"), "avoided ingredient", "avoided ingredients"),
    merged.diet !== device.diet && "a stricter diet",
    merged.jain && !device.jain && "Jain",
    merged.noOnionGarlic === true && device.noOnionGarlic !== true && "No onion, garlic",
    merged.halal === true && device.halal !== true && "Halal",
  ].filter((part): part is string => typeof part === "string");
  if (parts.length === 0) return null;
  const list =
    parts.length === 1
      ? parts[0]
      : `${parts.slice(0, -1).join(", ")} and ${String(parts.at(-1))}`;
  return `Adds ${String(list)}.`;
}
