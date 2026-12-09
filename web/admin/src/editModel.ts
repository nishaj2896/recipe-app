// The editor's pure parts: reading an amount typed by a person, and the
// "Your changes" list (a draft against the published version it was based on).

import { amount, words } from "./format";
import type { CatalogItem, ChangesetSummary, Ingredient, RecipeDocument } from "./types";

const VULGAR: Record<string, number> = {
  "¼": 0.25,
  "⅓": 0.33,
  "½": 0.5,
  "⅔": 0.67,
  "¾": 0.75,
};

// "1", "1.5", "1½", "⅓", "1 1/2", "1/3"; "to taste" and "" mean no amount.
// Returns null when the text isn't an amount.
export function parseAmount(text: string): number | "to taste" | undefined | null {
  const typed = text.trim().toLowerCase();
  if (!typed) return undefined;
  if (typed === "to taste") return "to taste";
  const match = /^(\d+(?:\.\d+)?)?\s*(?:([¼⅓½⅔¾])|(\d+)\/(\d+))?$/.exec(typed);
  if (!match || (!match[1] && !match[2] && !match[3])) return null;
  let value = match[1] ? Number(match[1]) : 0;
  if (match[2]) value += VULGAR[match[2]] ?? 0;
  if (match[3] && match[4]) {
    const below = Number(match[4]);
    if (!below) return null;
    value += Math.round((Number(match[3]) / below) * 100) / 100;
  }
  return value > 0 ? value : null;
}

export function amountText(item: Ingredient): string {
  if (item.to_taste && item.amount === undefined) return "to taste";
  return amount(item.amount);
}

export interface Change {
  kind: "added" | "removed" | "changed";
  text: string;
}

const SCALARS: [keyof RecipeDocument, string, string][] = [
  ["name", "Name", ""],
  ["serves", "Serves", ""],
  ["prep_minutes", "Prep", " m"],
  ["cook_minutes", "Cook", " m"],
  ["cuisine", "Cuisine", ""],
];

function measure(item: Ingredient): string {
  if (item.amount === undefined) return item.to_taste ? "to taste" : "";
  return [amount(item.amount), item.unit].filter(Boolean).join(" ");
}

export function changesOf(
  before: RecipeDocument,
  after: RecipeDocument,
  names: Record<string, string>,
): Change[] {
  const changes: Change[] = [];
  const name = (id: string) => names[id] ?? words(id);

  for (const [key, label, unit] of SCALARS) {
    const old = before[key];
    const now = after[key];
    if (old !== now) {
      const shown = (v: unknown) =>
        typeof v === "string" || typeof v === "number" ? `${v}${unit}` : "none";
      changes.push({ kind: "changed", text: `${label} ${shown(old)} → ${shown(now)}` });
    }
  }
  for (const key of ["courses", "moods"] as const) {
    const old = new Set(before[key] ?? []);
    const now = new Set(after[key] ?? []);
    for (const added of now) {
      if (!old.has(added)) changes.push({ kind: "added", text: words(added) });
    }
    for (const removed of old) {
      if (!now.has(removed)) changes.push({ kind: "removed", text: words(removed) });
    }
  }

  const oldItems = new Map((before.ingredients ?? []).map((i) => [i.id, i]));
  const newItems = new Map((after.ingredients ?? []).map((i) => [i.id, i]));
  for (const [id, item] of newItems) {
    const was = oldItems.get(id);
    if (!was) {
      changes.push({ kind: "added", text: `${name(id)} ${measure(item)}`.trim() });
    } else if (measure(was) !== measure(item)) {
      changes.push({
        kind: "changed",
        text: `${name(id)} ${measure(was) || "none"} → ${measure(item) || "none"}`,
      });
    } else if ((was.note ?? "") !== (item.note ?? "")) {
      changes.push({ kind: "changed", text: `${name(id)} note` });
    }
  }
  for (const [id] of oldItems) {
    if (!newItems.has(id)) changes.push({ kind: "removed", text: name(id) });
  }
  const oldOrder = [...oldItems.keys()].filter((id) => newItems.has(id));
  const newOrder = [...newItems.keys()].filter((id) => oldItems.has(id));
  if (oldOrder.join() !== newOrder.join()) {
    changes.push({ kind: "changed", text: "Ingredient order" });
  }

  const oldSteps = before.steps ?? [];
  const newSteps = after.steps ?? [];
  const edited: number[] = [];
  for (let i = 0; i < Math.max(oldSteps.length, newSteps.length); i++) {
    if (oldSteps[i] !== newSteps[i]) edited.push(i + 1);
  }
  if (edited.length) {
    changes.push({
      kind: "changed",
      text:
        oldSteps.length === newSteps.length
          ? `${edited.length === 1 ? "Step" : "Steps"} ${listed(edited)}`
          : `Steps: ${oldSteps.length} → ${newSteps.length}`,
    });
  }

  const oldPairs = (before.pairs_with as string[] | undefined) ?? [];
  const newPairs = (after.pairs_with as string[] | undefined) ?? [];
  if (oldPairs.join() !== newPairs.join()) {
    changes.push({ kind: "changed", text: "Pairs well with" });
  }
  return changes;
}

function listed(numbers: number[]): string {
  if (numbers.length < 2) return numbers.join("");
  return `${numbers.slice(0, -1).join(", ")} and ${numbers[numbers.length - 1]}`;
}

// The ingredient picker: best match first, ingredients already in the recipe
// left out.
const MAX_SUGGESTIONS = 6;

export function matchIngredients(
  catalog: CatalogItem[],
  typed: string,
  used: Set<string>,
): CatalogItem[] {
  const q = typed.trim().toLowerCase();
  if (q.length < 2) return [];
  const score = (item: CatalogItem): number => {
    const name = item.name.toLowerCase();
    if (name === q) return 0;
    if (name.startsWith(q)) return 1;
    if (item.search_terms.some((t) => t.toLowerCase().startsWith(q))) return 2;
    if (name.includes(q) || item.id.includes(q)) return 3;
    if (item.search_terms.some((t) => t.toLowerCase().includes(q))) return 4;
    return 9;
  };
  return catalog
    .filter((item) => !used.has(item.id))
    .map((item) => [score(item), item] as const)
    .filter(([s]) => s < 9)
    .sort((a, b) => a[0] - b[0] || a[1].name.localeCompare(b[1].name))
    .slice(0, MAX_SUGGESTIONS)
    .map(([, item]) => item);
}

// How the changesets list and page name a changeset's state.
export function changesetChip(c: ChangesetSummary): { label: string; tone: string } {
  if (c.status === "open") {
    return c.passed === false
      ? { label: "Checks failed", tone: "stop" }
      : { label: "Draft", tone: "draft" };
  }
  if (c.status === "submitted") return { label: "Submitted", tone: "warn" };
  if (c.status === "published") return { label: "Published", tone: "pub" };
  return { label: "Withdrawn", tone: "sup" };
}

export function checksLine(c: ChangesetSummary): string {
  if (c.passed === null) return c.recipe_count ? "Not checked yet" : "No recipes yet";
  if (!c.passed) return "Checks found problems";
  const safety = [
    c.looser ? `${c.looser} looser` : "",
    c.stricter ? `${c.stricter} stricter` : "",
  ].filter(Boolean);
  const parts = [safety.length ? safety.join(" · ") : "Checks pass"];
  if (c.status === "submitted") parts.push("waiting for review");
  return parts.join(" · ");
}
