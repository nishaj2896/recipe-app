import type { CatalogIngredient, RecipeIngredient } from "../api/client";
import { findSpokenAt } from "../pantry/spoken";

/**
 * How much of an ingredient a step uses, read from the words just before
 * its name: "one of the onions" is 1, "half the rice" is a half, "the
 * rest of the onions" is some part, and a plain "the onions" is all of it.
 * Steps never state amounts (ADR-0016 rule 3, amended
 * 2026-12-03), so this is how a step card avoids showing 2 onions for a
 * step that uses one. Wording the parser doesn't know shows the total.
 */
export type Share =
  | { kind: "all" }
  | { kind: "count"; count: number }
  | { kind: "fraction"; fraction: number; words: string }
  | { kind: "part" };

const ALL: Share = { kind: "all" };
const PART: Share = { kind: "part" };

/** Phrases that end right before the name (or before a word or two describing it). */
const BEFORE: readonly [string, Share][] = [
  ["one of the", { kind: "count", count: 1 }],
  ["two of the", { kind: "count", count: 2 }],
  ["three of the", { kind: "count", count: 3 }],
  ["half the", { kind: "fraction", fraction: 1 / 2, words: "half of" }],
  ["half of the", { kind: "fraction", fraction: 1 / 2, words: "half of" }],
  ["a third of the", { kind: "fraction", fraction: 1 / 3, words: "a third of" }],
  ["two thirds of the", { kind: "fraction", fraction: 2 / 3, words: "two thirds of" }],
  ["a quarter of the", { kind: "fraction", fraction: 1 / 4, words: "a quarter of" }],
  [
    "three quarters of the",
    { kind: "fraction", fraction: 3 / 4, words: "three quarters of" },
  ],
  ["the rest of the", PART],
  ["rest of the", PART],
  ["the last of the", PART],
  ["the remaining", PART],
  ["remaining", PART],
  ["the other", PART],
  ["another", { kind: "count", count: 1 }],
  ["some of the", PART],
  ["a little of the", PART],
  ["a little more of the", PART],
  ["more of the", PART],
];

/** Words that end a description, so "half the rice and onions" isn't half the onions. */
const BREAKS = new Set([
  "and",
  "or",
  "with",
  "then",
  "to",
  "into",
  "in",
  "on",
  "over",
  "from",
]);

/**
 * Words that make a count apply to each of something else ("press one of
 * the cashews into the middle of each"), so the step uses more than the
 * count. Looked for within a few words after the name.
 */
const PER = new Set(["each", "per", "every"]);
const PER_WINDOW = 6;

/** Up to two describing words may sit between the phrase and the name ("half the chopped onions"). */
const MAX_GAP = 2;

function shareAt(
  words: readonly string[],
  start: number,
  taken: ReadonlySet<number>,
): Share {
  for (let gap = 0; gap <= MAX_GAP; gap++) {
    const end = start - gap; // the phrase ends just before `end`
    const between = words.slice(end, start);
    if (between.some((word, i) => BREAKS.has(word) || taken.has(end + i))) return ALL;
    for (const [phrase, share] of BEFORE) {
      const parts = phrase.split(" ");
      const from = end - parts.length;
      if (from >= 0 && words.slice(from, end).join(" ") === phrase) return share;
    }
  }
  return ALL;
}

/**
 * For each step, the share of each ingredient it names, by the first place
 * the step names it. Uses the same matcher as `stepIngredients`.
 */
export function stepShares(
  steps: readonly string[],
  ingredients: readonly RecipeIngredient[],
  catalog: readonly Pick<CatalogIngredient, "id" | "search_terms">[] = [],
): Map<RecipeIngredient, Share>[] {
  const otherNames = new Map(catalog.map((item) => [item.id, item.search_terms]));
  return steps.map((step) => {
    const { words, matches } = findSpokenAt(
      ingredients,
      step,
      (item) => otherNames.get(item.id) ?? [],
    );
    // Words that name some ingredient: never a describing word.
    const taken = new Set(
      matches.flatMap((m) => Array.from({ length: m.length }, (_, i) => m.start + i)),
    );
    const shares = new Map<RecipeIngredient, Share>();
    for (const match of matches) {
      if (shares.has(match.item)) continue;
      let share = shareAt(words, match.start, taken);
      const end = match.start + match.length;
      const after = words.slice(end, end + PER_WINDOW);
      if (share.kind === "count" && after.some((word) => PER.has(word))) share = ALL;
      shares.set(match.item, share);
    }
    return shares;
  });
}

/** Units counted in whole things, where "1 of 2 medium" makes sense. */
const COUNTED = new Set([
  "small",
  "medium",
  "large",
  "small-head",
  "bunch",
  "piece",
  "clove",
  "sprig",
  "slice",
  "leaf",
  "can",
]);

/** Fractions a count can be shown as when it doesn't scale to a whole number. */
const NAMED: readonly [number, string][] = [
  [1 / 2, "half of"],
  [1 / 3, "a third of"],
  [2 / 3, "two thirds of"],
  [1 / 4, "a quarter of"],
  [3 / 4, "three quarters of"],
];

const EPSILON = 1e-9;

/**
 * The amount a step card shows (product decision, 2026-12-03): "1 of 2
 * medium" or "half of 2 cups" when the step says how much, "2 medium in
 * all" when it uses only some ("the rest of the onions"), and the plain
 * total otherwise.
 *
 * `total` is the amount already scaled to the chosen servings; `base` is
 * the recipe's own amount and `scale` is servings / serves. A step's words
 * are written for the base servings, so a count is scaled too: "one of the
 * onions" from 2 is "2 of 4 medium" when cooking for twice as many, and
 * "half of 3 medium" at one and a half times.
 */
export function shareAmount(
  share: Share,
  total: string,
  unit: string | null,
  base: number | null,
  scale: number,
): string {
  switch (share.kind) {
    case "all":
      return total;
    case "fraction":
      return `${share.words} ${total}`;
    case "part":
      return `${total} in all`;
    case "count": {
      if (base === null || base <= 0 || share.count >= base || !(scale > 0)) {
        return `${total} in all`;
      }
      const scaled = share.count * scale;
      const whole = Math.round(scaled);
      const shown = /^(\d+)\s/.exec(total);
      const totalWhole = shown ? Number(shown[1]) : Number.NaN;
      if (
        unit !== null &&
        COUNTED.has(unit) &&
        whole >= 1 &&
        Math.abs(scaled - whole) < EPSILON &&
        totalWhole > whole
      ) {
        return `${String(whole)} of ${total}`;
      }
      const part = share.count / base;
      const named = NAMED.find(([value]) => Math.abs(value - part) < EPSILON);
      return named ? `${named[1]} ${total}` : `${total} in all`;
    }
  }
}
