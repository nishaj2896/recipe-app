import { grams, type Nutrition } from "./nutrition";

export interface NutritionBox {
  label: string;
  value: string;
  /** Protein and fibre stand out, as everywhere else. */
  lead: boolean;
}

/**
 * The recipe screen's per-serving boxes (ADR-0020 rule 8 as amended):
 * protein, fibre and calories, then carbs, fat and sugar. Calories go when
 * the user hides them.
 */
export function nutritionBoxes(
  nutrition: Nutrition,
  showCalories: boolean,
): NutritionBox[] {
  return [
    { label: "Protein", value: grams(nutrition.protein_g), lead: true },
    { label: "Fibre", value: grams(nutrition.fibre_g), lead: true },
    ...(showCalories
      ? [{ label: "kcal", value: String(nutrition.kcal), lead: false }]
      : []),
    { label: "Carbs", value: grams(nutrition.carbs_g), lead: false },
    { label: "Fat", value: grams(nutrition.fat_g), lead: false },
    { label: "Sugar", value: grams(nutrition.sugar_g), lead: false },
  ];
}
