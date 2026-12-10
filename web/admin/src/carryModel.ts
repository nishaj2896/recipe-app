// How the screens describe a carried draft (ADR-0028 rule 3): the server
// names each place that changed as a field ("serves") or a list item
// ("steps.5", counted from 1). These turn them into words.

import type { Draft } from "./types";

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

/** Steps (1-based) that both sides changed, after a carry. */
export function bothChangedSteps(draft: Draft): Set<number> {
  const found = new Set<number>();
  for (const place of draft.carried?.both ?? []) {
    const [key, index] = place.split(".");
    if (key === "steps" && index !== undefined) found.add(Number(index));
  }
  return found;
}

export function outOfDate(draft: Pick<Draft, "based_on" | "published_version">): boolean {
  return draft.based_on !== draft.published_version;
}
