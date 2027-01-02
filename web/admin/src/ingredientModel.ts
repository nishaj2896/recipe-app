// What the ingredient screens work out in the page: the list's filters, the
// editor's field changes, and the "What this changes" summary.

import { words } from "./format";
import type {
  AffectedRecipe,
  CatalogRow,
  ChangesetDetail,
  Me,
  IngredientDocument,
  NutrientEntry,
  WeightEntry,
} from "./types";

export const NUTRITION_LABEL: Record<string, string> = {
  usda: "USDA",
  closest: "Closest record",
  none: "None yet",
};

export const STATES = ["as-sold", "raw", "cooked", "dry"] as const;

// The units the catalog's kitchen measures use today.
export const UNITS = [
  "cup",
  "tbsp",
  "tsp",
  "piece",
  "small",
  "medium",
  "large",
  "slice",
  "clove",
  "leaf",
  "bunch",
  "small-head",
  "can",
  "ml",
  "l",
] as const;

export const NUMBERS = [
  ["kcal", "Energy", "kcal"],
  ["protein_g", "Protein", "g"],
  ["carbs_g", "Carbs", "g"],
  ["fat_g", "Fat", "g"],
  ["fibre_g", "Fibre", "g"],
  ["sugar_g", "Sugar", "g"],
  ["iron_mg", "Iron", "mg"],
] as const;

export function dietTone(diet: string): string {
  if (diet === "vegan") return "vegan";
  if (diet === "non_veg") return "nv";
  if (diet === "egg") return "egg";
  return "veg";
}

// Lower case, accents off: "Pánir" finds "panir".
export function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
}

export interface CatalogFilters {
  q: string;
  category: string;
  allergen: string;
  nutrition: string;
  photo: string;
}

export function filterCatalog(rows: CatalogRow[], filters: CatalogFilters): CatalogRow[] {
  const q = fold(filters.q);
  const found = rows.filter((row) => {
    if (filters.category && row.category.id !== filters.category) return false;
    if (filters.allergen === "none" && row.allergens.length) return false;
    if (
      filters.allergen &&
      filters.allergen !== "none" &&
      !row.allergens.includes(filters.allergen)
    )
      return false;
    if (filters.nutrition && row.nutrition !== filters.nutrition) return false;
    if (filters.photo === "has" && !row.photo) return false;
    if (filters.photo === "missing" && row.photo) return false;
    if (!q) return true;
    return [row.name, row.id, ...row.search_terms].some((word) => fold(word).includes(q));
  });
  if (!q) return found;
  // A name that starts with what was typed comes first.
  const starts = (row: CatalogRow) => (fold(row.name).startsWith(q) ? 0 : 1);
  return [...found].sort((a, b) => starts(a) - starts(b));
}

// The ingredient's own nutrient record (not a variant's).
export function ownNutrients(document: IngredientDocument): NutrientEntry | undefined {
  return (document.nutrients ?? []).find((row) => row.id === document.ingredient.id);
}

export function withNutrients(
  document: IngredientDocument,
  change: (entry: NutrientEntry) => NutrientEntry,
): IngredientDocument {
  const id = document.ingredient.id;
  const rows = document.nutrients ?? [];
  const own = rows.find((row) => row.id === id);
  const next = change(own ?? { id });
  return {
    ...document,
    nutrients: own ? rows.map((row) => (row.id === id ? next : row)) : [next, ...rows],
  };
}

export function withWeights(
  document: IngredientDocument,
  weights: WeightEntry[],
): IngredientDocument {
  return { ...document, weights };
}

// Search terms the draft adds, against the published version.
export function addedTerms(
  draft: IngredientDocument,
  published: IngredientDocument,
): string[] {
  const before = new Set((published.ingredient.search_terms ?? []).map(fold));
  return (draft.ingredient.search_terms ?? []).filter((term) => !before.has(fold(term)));
}

const LABELS: Record<string, string> = {
  name: "Name",
  category: "Category",
  class: "Pantry class",
  diet: "Diet",
  jain: "Jain",
  allergens: "Allergens",
  search_terms: "Search terms",
  fdc_id: "USDA record",
  fdc_name: "USDA record name",
  state: "State",
  proxy: "Closest record",
  proxy_reason: "Why the closest record",
  kcal: "Energy",
  protein_g: "Protein",
  carbs_g: "Carbs",
  fat_g: "Fat",
  fibre_g: "Fibre",
  sugar_g: "Sugar",
  iron_mg: "Iron",
};

function shown(value: unknown): string {
  if (value === undefined || value === null || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "object") return JSON.stringify(value);
  // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-assertion -- unknown, but only numbers and strings are left
  return String(value as string | number);
}

export interface FieldChange {
  label: string;
  was: string;
  now: string;
}

// Every field the draft changes, in words, for "Compare with vN".
export function documentChanges(
  published: IngredientDocument,
  draft: IngredientDocument,
): FieldChange[] {
  const changes: FieldChange[] = [];
  const compare = (label: string, was: unknown, now: unknown) => {
    const before = shown(was);
    const after = shown(now);
    if (before !== after) changes.push({ label, was: before, now: after });
  };
  const a = published.ingredient;
  const b = draft.ingredient;
  // Jain is true unless the file says false.
  const jain = (fields: typeof a) => fields.jain !== false;
  for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) {
    if (key === "id" || key === "image") continue;
    if (key === "jain") compare("Jain", jain(a), jain(b));
    else compare(LABELS[key] ?? words(key), a[key], b[key]);
  }
  const byId = (rows: NutrientEntry[] = []) => new Map(rows.map((row) => [row.id, row]));
  const oldRows = byId(published.nutrients);
  const newRows = byId(draft.nutrients);
  for (const id of new Set([...oldRows.keys(), ...newRows.keys()])) {
    const was: Record<string, unknown> = oldRows.get(id) ?? {};
    const now: Record<string, unknown> = newRows.get(id) ?? {};
    const prefix = id === b.id ? "" : `${id}: `;
    for (const key of new Set([...Object.keys(was), ...Object.keys(now)])) {
      if (key === "id" || key === "variant_of") continue;
      compare(`${prefix}${LABELS[key] ?? words(key)}`, was[key], now[key]);
    }
  }
  const measures = (rows: WeightEntry[] = []) =>
    rows.map(
      (row) => `${row.id === b.id ? "" : `${row.id} `}1 ${row.unit} = ${row.grams} g`,
    );
  compare("Kitchen measures", measures(published.weights), measures(draft.weights));
  return changes;
}

// The per-serving moves across the affected recipes, as "+6 to +22".
export function range(
  affected: AffectedRecipe[],
  key: "kcal" | "protein_g",
): [number, number] | null {
  const moves: number[] = [];
  for (const recipe of affected) {
    const pair = recipe.nutrition[key];
    if (pair && pair[0] !== null && pair[1] !== null) moves.push(pair[1] - pair[0]);
  }
  if (!moves.length) return null;
  return [Math.min(...moves), Math.max(...moves)];
}

function signed(value: number, digits: number): string {
  const text = value.toFixed(digits).replace(/\.0+$/, "");
  return value > 0 ? `+${text}` : text.replace("-", "−");
}

export function rangeText(
  found: [number, number] | null,
  unit: string,
  digits = 0,
): string {
  if (!found) return "No change";
  const [low, high] = found;
  if (signed(low, digits) === signed(high, digits))
    return `${signed(low, digits)} ${unit}`;
  return `${signed(low, digits)} to ${signed(high, digits)} ${unit}`;
}

// "gains the high-protein badge" lines, counted per badge.
export function badgeMoves(affected: AffectedRecipe[]): {
  gains: [string, number][];
  losses: [string, number][];
} {
  const gains = new Map<string, number>();
  const losses = new Map<string, number>();
  for (const recipe of affected) {
    for (const note of recipe.notes) {
      const found = /^(gains|loses) the (.+) badge$/.exec(note);
      if (!found) continue;
      const into = found[1] === "gains" ? gains : losses;
      const badge = words(found[2] ?? "");
      into.set(badge, (into.get(badge) ?? 0) + 1);
    }
  }
  return { gains: [...gains], losses: [...losses] };
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count.toLocaleString()} ${count === 1 ? one : many}`;
}

const REVIEWERS = new Set(["owner", "publisher", "reviewer"]);

export interface Group {
  ingredients: string[];
  line: string;
  recipes: AffectedRecipe[];
  // The tick lines, "<recipe id>:<line>", as the report's looser_lines.
  lines: string[];
}

// Looser lines of the affected recipes, one group per ingredient and answer:
// "Ghee · now vegan" across 40 recipes is one decision, not 40.
export function looserGroups(affected: AffectedRecipe[]): Group[] {
  const groups = new Map<string, Group>();
  for (const recipe of affected) {
    const ingredients = recipe.ingredients ?? [];
    for (const line of recipe.looser) {
      const key = `${ingredients.join(",")}|${line}`;
      const group = groups.get(key) ?? { ingredients, line, recipes: [], lines: [] };
      group.recipes.push(recipe);
      group.lines.push(`${recipe.id}:${line}`);
      groups.set(key, group);
    }
  }
  return [...groups.values()];
}

// Why this person can't tick a line now, or null when they can.
export function tickBlocked(
  detail: ChangesetDetail,
  authors: string[],
  me: Me | undefined,
): string | null {
  const reviewer = me ? REVIEWERS.has(me.role) : false;
  const own = me !== undefined && authors.includes(me.email);
  if (detail.status !== "submitted") return "Can be confirmed once submitted";
  if (!detail.report_current) return "The report is out of date";
  if (!reviewer) return "Needs the reviewer role";
  if (own && me.role !== "owner")
    return "You wrote this change; another reviewer confirms it";
  return null;
}
