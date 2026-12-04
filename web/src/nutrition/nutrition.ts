import type { components } from "../api/schema";

export type Badge = components["schemas"]["Badge"];
export type CardNutrition = components["schemas"]["CardNutrition"];
export type Nutrition = components["schemas"]["Nutrition"];

/** What each badge says (ADR-0020 rule 6). Never "healthy" or a health claim. */
export const BADGE_LABELS: Record<Badge, string> = {
  "high-protein": "High protein",
  "source-of-protein": "Source of protein",
  "high-fibre": "High fibre",
  "source-of-fibre": "Source of fibre",
};

/** The swipe card shows only the "High" badges (ADR-0020 rule 6). */
export const CARD_BADGES: readonly Badge[] = ["high-protein", "high-fibre"];

/**
 * Reference intakes for the "% RI" on the recipe screen (ADR-0020 rule 8):
 * protein 50 g (EU/UK), fibre 30 g (UK guidance).
 */
export const REFERENCE_INTAKE_G = { protein: 50, fibre: 30 } as const;

/**
 * "About these numbers", behind the (i) on the nutrition sheet (ADR-0009
 * rule 10, amending recipe-app ADR-0020 rule 8: the note moves off the
 * page, one tap away, and says more).
 */
export const ABOUT_NUMBERS: readonly string[] = [
  "Estimated from the recipe's main ingredients (USDA data).",
  "Cooking oil isn't counted; ghee and butter are.",
  "Sugar is total sugar: natural (milk, fruit, vegetables) and added.",
  `RI is reference intake, what an average adult needs a day: ${String(REFERENCE_INTAKE_G.protein)} g protein, ${String(REFERENCE_INTAKE_G.fibre)} g fibre. 28% RI means one serving gives 28% of that.`,
  "A guide, not medical advice.",
];

/** The one line on the recipe page: protein, fibre and (unless turned off) calories. */
export function stripParts(
  nutrition: Nutrition,
  showCalories: boolean,
): { amount: string; what: string }[] {
  const parts = [
    { amount: grams(nutrition.protein_g), what: "protein" },
    { amount: grams(nutrition.fibre_g), what: "fibre" },
  ];
  if (showCalories) parts.push({ amount: String(nutrition.kcal), what: "kcal" });
  return parts;
}

/** 24 g, or 8.5 g: the API already rounded to 1 decimal under 10. */
export function grams(value: number): string {
  return `${String(value)} g`;
}

/** A whole-number share of a reference intake. */
export function percentOf(value: number, reference: number): number {
  return Math.round((100 * value) / reference);
}

/**
 * The card's summary line (ADR-0020 rule 8): time, calories, protein and
 * fibre. "Show calories" off drops the calories and nothing else. Each part
 * keeps its words together, so a narrow card wraps only between parts.
 */
export function cardLine(
  totalMinutes: number,
  nutrition: CardNutrition | null,
  showCalories: boolean,
): string {
  const parts = [`${String(totalMinutes)} m`];
  if (nutrition) {
    if (showCalories) parts.push(`${String(nutrition.kcal)} kcal`);
    parts.push(
      `${grams(nutrition.protein_g)} protein`,
      `${grams(nutrition.fibre_g)} fibre`,
    );
  }
  return parts.map((part) => part.replaceAll(" ", NBSP)).join(" · ");
}

const NBSP = "\u00a0";
