import type { Allergen, DeviceData, Diet } from "../store/device";
import { allergensWithSwap, NOT_HALAL_IDS, ONION_GARLIC_IDS } from "./freeFrom";

export type FoodRules = Pick<
  DeviceData,
  "diet" | "jain" | "avoidAllergens" | "avoidIngredients"
> &
  Partial<Pick<DeviceData, "noOnionGarlic" | "halal">>;

/** What the app knows about a recipe to check it against the food rules. */
export interface Checkable {
  diet: Diet;
  jain: boolean;
  allergens: readonly Allergen[];
  ingredient_ids: readonly string[];
  /** Its only gluten is oats (ADR-0012 rule 18). */
  gluten_free_oats?: boolean;
}

/** Each diet lets through itself and every stricter one (ADR-0002 rule 6). */
const ALLOWED: Record<Diet, readonly Diet[]> = {
  non_veg: ["non_veg", "egg", "vegetarian", "vegan"],
  egg: ["egg", "vegetarian", "vegan"],
  vegetarian: ["vegetarian", "vegan"],
  vegan: ["vegan"],
};

/** Where a recipe breaks the food rules; all empty when it keeps them. */
export interface Breaks {
  diet: boolean;
  jain: boolean;
  allergens: Allergen[];
  ingredientIds: string[];
  /** Onion, garlic or other allium ids, when "No onion, garlic" is on (ADR-0012 rule 15). */
  onionGarlic: string[];
  /** Pork, alcohol, gelatin or rennet ids, when Halal is on (ADR-0012 rule 16). */
  notHalal: string[];
}

/** The same test the deck runs on the server (ADR-0012 rule 4), on the device. */
export function breaks(recipe: Checkable, rules: FoodRules): Breaks {
  return {
    diet: rules.diet !== null && !ALLOWED[rules.diet].includes(recipe.diet),
    jain: rules.jain && !recipe.jain,
    // Gluten from oats alone doesn't count: gluten-free oats stand in.
    allergens: rules.avoidAllergens.filter((item) =>
      allergensWithSwap(recipe, rules.avoidAllergens).includes(item),
    ),
    ingredientIds: rules.avoidIngredients.filter((id) =>
      recipe.ingredient_ids.includes(id),
    ),
    onionGarlic:
      rules.noOnionGarlic === true
        ? recipe.ingredient_ids.filter((id) => ONION_GARLIC_IDS.has(id))
        : [],
    notHalal:
      rules.halal === true
        ? recipe.ingredient_ids.filter((id) => NOT_HALAL_IDS.has(id))
        : [],
  };
}

export function keepsRules(recipe: Checkable, rules: FoodRules): boolean {
  const found = breaks(recipe, rules);
  return (
    !found.diet &&
    !found.jain &&
    found.allergens.length === 0 &&
    found.ingredientIds.length === 0 &&
    found.onionGarlic.length === 0 &&
    found.notHalal.length === 0
  );
}
