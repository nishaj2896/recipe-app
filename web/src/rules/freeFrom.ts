import type { Allergen } from "../store/device";
import { ALLERGENS, keysOf } from "./labels";

/**
 * The food rules screen's "Free from" tiles (ADR-0012 rule 15).
 * Gluten, dairy, nuts and egg are allergens the deck already avoids; "No
 * onion, garlic" is its own rule.
 */
export type FreeFromId = "gluten" | "dairy" | "nuts" | "egg" | "onion-garlic";

export interface FreeFrom {
  id: FreeFromId;
  label: string;
  hint: string;
  /** The allergens the tile stands for; none for onion and garlic. */
  allergens: readonly Allergen[];
}

export const FREE_FROM: readonly FreeFrom[] = [
  {
    id: "gluten",
    label: "Gluten-free",
    hint: "No wheat, barley, rye, oats or regular soy sauce",
    allergens: ["gluten"],
  },
  {
    id: "dairy",
    label: "Dairy-free",
    hint: "No milk, curd, paneer, ghee, butter or cheese",
    allergens: ["dairy"],
  },
  {
    id: "nuts",
    label: "Nut-free",
    hint: "No peanuts, cashews, almonds or other nuts",
    allergens: ["peanuts", "tree-nuts"],
  },
  {
    id: "egg",
    label: "Egg-free",
    hint: "No eggs, mayo or egg noodles",
    allergens: ["egg"],
  },
  {
    id: "onion-garlic",
    label: "No onion, garlic",
    hint: "Also leaves out shallots, leeks and chives",
    allergens: [],
  },
];

const ON_TILES = new Set<Allergen>(FREE_FROM.flatMap((item) => item.allergens));

/** The allergens left for the "more" pills, in the label order. */
export const MORE_ALLERGENS: readonly Allergen[] = keysOf(ALLERGENS).filter(
  (allergen) => !ON_TILES.has(allergen),
);

export interface FreeFromState {
  avoidAllergens: readonly Allergen[];
  noOnionGarlic: boolean;
}

/** A tile is on when any of its allergens is avoided, so an old lone "Peanuts" still shows. */
export function isFreeFrom(item: FreeFrom, state: FreeFromState): boolean {
  if (item.id === "onion-garlic") return state.noOnionGarlic;
  return item.allergens.some((allergen) => state.avoidAllergens.includes(allergen));
}

/** Turns a tile on (all its allergens) or off (none of them), keeping the order. */
export function toggleFreeFrom(item: FreeFrom, state: FreeFromState): FreeFromState {
  const on = isFreeFrom(item, state);
  if (item.id === "onion-garlic") return { ...state, noOnionGarlic: !on };
  const rest = state.avoidAllergens.filter(
    (allergen) => !item.allergens.includes(allergen),
  );
  return { ...state, avoidAllergens: on ? rest : [...rest, ...item.allergens] };
}

/**
 * The ingredient ids "No onion, garlic" leaves out: a copy of the API's
 * domain/food_rules.py ONION_GARLIC_IDS (the alliums, then ready-made items
 * that usually carry them), for the recipe screen's note on a recipe opened
 * from search. The deck itself asks the API.
 * tests/test_web_food_rules.py fails when the two differ.
 */
export const ONION_GARLIC_IDS: ReadonlySet<string> = new Set([
  "chilli-garlic-sauce",
  "chives",
  "dried-chives",
  "garlic",
  "garlic-powder",
  "ginger-garlic-paste",
  "leek",
  "onion",
  "onion-powder",
  "shallot",
  "spring-garlic",
  "spring-onions",
  "barbecue-sauce",
  "black-bean-sauce",
  "cajun-seasoning",
  "chicken-stock",
  "chilli-oil",
  "everything-bagel-seasoning",
  "green-chutney",
  "harissa",
  "hoisin-sauce",
  "instant-noodles",
  "jerk-seasoning",
  "ketchup",
  "kimchi",
  "kitchen-king-masala",
  "lemon-pepper",
  "meat-masala",
  "pasta-sauce",
  "pesto",
  "pizza-sauce",
  "salsa",
  "schezwan-sauce",
  "sriracha",
  "sweet-chilli-sauce",
  "taco-seasoning",
  "tandoori-masala",
  "tartar-sauce",
  "teriyaki-sauce",
  "thai-curry-paste",
  "vegetable-stock",
  "worcestershire-sauce",
]);

/** Hing (asafoetida): not gluten here, but often cut with wheat flour. */
export const HING_ID = "asafoetida";

/** The tags a recipe earns from its allergens: never a claim the data can't back. */
export function freeFromTags(allergens: readonly Allergen[]): string[] {
  return [
    ...(allergens.includes("gluten") ? [] : ["Gluten-free"]),
    ...(allergens.includes("dairy") ? [] : ["Dairy-free"]),
  ];
}

/**
 * The tags for a swipe card. A card has no room for the hing footnote the
 * recipe screen carries, so a recipe that uses hing loses its card
 * "Gluten-free" tag; the recipe screen still shows it with the footnote.
 */
export function cardFreeFromTags(
  allergens: readonly Allergen[],
  ingredientIds: readonly string[],
): string[] {
  const tags = freeFromTags(allergens);
  return ingredientIds.includes(HING_ID)
    ? tags.filter((tag) => tag !== "Gluten-free")
    : tags;
}
