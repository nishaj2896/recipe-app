import type { Allergen, Diet, MoodPicks } from "../store/device";
import {
  ALLERGENS,
  COURSES_SHORT,
  DIET_CHOICES,
  dietChoice,
  MOODS,
  TIMES,
  WEATHER,
} from "./labels";
import { onlyShowNames } from "./onlyShow";

/**
 * The food rules chip on the deck, such as "Veg · No peanuts", "Jain ·
 * Avoiding 3" or "Any diet · High protein". `ingredientName` names an
 * avoided ingredient.
 */
export function foodRulesSummary(
  rules: {
    diet: Diet | null;
    jain: boolean;
    avoidAllergens: readonly Allergen[];
    avoidIngredients: readonly string[];
    noOnionGarlic?: boolean;
    halal?: boolean;
    highProteinOnly?: boolean;
    highFibreOnly?: boolean;
    ironRichOnly?: boolean;
    lighterCarbsOnly?: boolean;
  },
  ingredientName: (id: string) => string | undefined,
): string {
  const choice = dietChoice(rules.diet, rules.jain);
  const diet = [
    DIET_CHOICES.find((item) => item.id === choice)?.short ?? "Any diet",
    ...(rules.halal === true ? ["Halal"] : []),
    ...onlyShowNames(rules),
  ].join(" · ");
  const avoided = [
    ...rules.avoidAllergens.map((allergen) => ALLERGENS[allergen]),
    ...(rules.noOnionGarlic ? ["Onion, garlic"] : []),
    ...rules.avoidIngredients.map((id) => ingredientName(id) ?? id),
  ];
  if (avoided.length === 0) return diet;
  if (avoided.length === 1) return `${diet} · No ${avoided[0]?.toLowerCase() ?? ""}`;
  return `${diet} · Avoiding ${String(avoided.length)}`;
}

/**
 * The mood chip on the deck: "Snacks · 30 min · Spicy, Tangy · Rainy-day
 * cosy" (ADR-0012 rule 12), or null with nothing picked.
 */
export function moodSummary(mood: MoodPicks): string | null {
  const parts = [
    mood.courses.map((course) => COURSES_SHORT[course]).join(", "),
    mood.time === "any" ? "" : TIMES[mood.time],
    mood.moods.map((item) => MOODS[item]).join(", "),
    mood.weather.map((item) => WEATHER[item]).join(", "),
  ].filter((part) => part !== "");
  return parts.length === 0 ? null : parts.join(" · ");
}

/** How many things the mood screen has picked; a time choice counts as one. */
export function pickedCount(mood: MoodPicks): number {
  return (
    mood.courses.length +
    mood.moods.length +
    mood.weather.length +
    (mood.time === "any" ? 0 : 1)
  );
}

/**
 * The picks for "Show more?" when the first deck runs short (ADR-0012 rule
 * 13): without courses; null when none is picked. Moods and weather never
 * filter (ADR-0012 rule 19) and the time is kept, so none is dropped.
 */
export function widened(mood: MoodPicks): MoodPicks | null {
  if (mood.courses.length > 0) return { ...mood, courses: [] };
  return null;
}
