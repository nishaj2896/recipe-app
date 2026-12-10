// How the screens describe a carried draft (ADR-0028 rule 3): the server
// names each place that changed as a field ("serves") or a list item
// ("steps.5", counted from 1). These turn them into words.

import type { Conflict, Draft } from "./types";

const FIELDS: Record<string, [one: string, many: string]> = {
  steps: ["Step", "Steps"],
  ingredients: ["Ingredient", "Ingredients"],
  courses: ["Course", "Courses"],
  moods: ["Mood", "Moods"],
  pairs_with: ["Pairing", "Pairings"],
  also_known_as: ["Other name", "Other names"],
};

const NAMES: Record<string, string> = {
  name: "Name",
  serves: "Serves",
  prep_minutes: "Prep time",
  cook_minutes: "Cook time",
  plan_ahead: "Plan ahead",
  image: "Photo",
  cuisine: "Cuisine",
  steps: "Steps",
  ingredients: "Ingredients",
};

function fieldName(key: string): string {
  return NAMES[key] ?? key.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
}

function joined(items: string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1] ?? ""}`;
}

/** "steps.1", "steps.4", "serves" -> ["Steps 1 and 4", "Serves"]. */
export function describePlaces(places: string[]): string[] {
  const order: string[] = [];
  const items = new Map<string, number[]>();
  for (const place of places) {
    const [key = place, index] = place.split(".");
    if (!items.has(key)) {
      order.push(key);
      items.set(key, []);
    }
    if (index !== undefined) items.get(key)?.push(Number(index));
  }
  return order.map((key) => {
    const numbers = items.get(key) ?? [];
    const [one, many] = FIELDS[key] ?? [fieldName(key), fieldName(key)];
    if (numbers.length === 0) return fieldName(key);
    return `${numbers.length === 1 ? one : many} ${joined(numbers.map(String))}`;
  });
}

/** Steps (1-based) that both sides reworded, one for one, after a carry,
 * with the published wording, for the note under the step. Other conflicts
 * (added, removed or moved steps, ingredients, fields) are listed in the
 * "Updated" notice. */
export function stepConflicts(draft: Draft): Map<number, string> {
  const found = new Map<number, string>();
  for (const { places, published } of draft.carried?.conflicts ?? []) {
    const [place] = places;
    if (places.length !== 1 || !place?.startsWith("steps.")) continue;
    if (!Array.isArray(published) || published.length !== 1) continue;
    const [step] = published as unknown[];
    if (typeof step === "string") found.set(Number(place.split(".")[1]), step);
  }
  return found;
}

function valueText(value: unknown, names: Record<string, string>): string {
  if (value === null || value === undefined) return "nothing";
  if (typeof value === "string") return `“${value}”`;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    return value.length
      ? value.map((item) => valueText(item, names)).join("; ")
      : "nothing";
  }
  if (typeof value === "object") {
    const item = value as Record<string, unknown>;
    if (typeof item.id === "string") {
      const parts = [names[item.id] ?? item.id.replaceAll("-", " ")];
      if (typeof item.amount === "number") parts.push(String(item.amount));
      if (typeof item.unit === "string") parts.push(item.unit);
      if (item.to_taste === true) parts.push("to taste");
      return parts.join(" ");
    }
  }
  return JSON.stringify(value);
}

/** "Step 3: v4 has “Fry until no pink remains.”" */
export function describeConflict(
  conflict: Conflict,
  version: number,
  names: Record<string, string> = {},
): string {
  const where = describePlaces(conflict.places).join(", ");
  return `${where}: v${String(version)} has ${valueText(conflict.published, names)}`;
}

export function outOfDate(draft: Pick<Draft, "based_on" | "published_version">): boolean {
  return draft.based_on !== draft.published_version;
}
