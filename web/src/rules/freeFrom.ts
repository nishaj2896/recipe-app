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
 * "Gluten-free" tag, unless the user chose gluten-free: then it shows as
 * "Gluten-free *", pointing to the recipe page's footnote, so a rule they
 * picked is never swapped for one they didn't.
 */
export function cardFreeFromTags(
  allergens: readonly Allergen[],
  ingredientIds: readonly string[],
  glutenChosen = false,
): string[] {
  const tags = freeFromTags(allergens);
  if (!ingredientIds.includes(HING_ID)) return tags;
  return glutenChosen
    ? tags.map((tag) => (tag === "Gluten-free" ? "Gluten-free *" : tag))
    : tags.filter((tag) => tag !== "Gluten-free");
}

/**
 * Shop-bought sauces, stocks, pastes, seasoning mixes and blended masalas
 * (sambar powder, kitchen king, tandoori) that are usually gluten-free but
 * where some brands add wheat, malt, thickeners or hing. A gluten-free recipe
 * that uses one names it in its footnote. Single spices (chilli powder,
 * turmeric) and garam masala don't count. Hing has its own warning. tests/test_web_food_rules.py checks every id is in the catalog.
 */
export const GLUTEN_LABEL_CHECK_IDS: ReadonlySet<string> = new Set([
  "baharat",
  "barbecue-sauce",
  "berbere",
  "biryani-masala",
  "cajun-seasoning",
  "chaat-masala",
  "chai-masala",
  "chicken-stock",
  "chilli-garlic-sauce",
  "chinese-five-spice",
  "chole-masala",
  "curry-powder",
  "dijon-mustard",
  "fish-masala",
  "fish-sauce",
  "furikake",
  "goda-masala",
  "harissa",
  "horseradish-sauce",
  "hot-sauce",
  "japanese-mayonnaise",
  "jerk-seasoning",
  "ketchup",
  "kitchen-king-masala",
  "mayonnaise",
  "meat-masala",
  "pasta-sauce",
  "pav-bhaji-masala",
  "pesto",
  "pizza-sauce",
  "ras-el-hanout",
  "rasam-powder",
  "salsa",
  "sambar-powder",
  "shichimi-togarashi",
  "sriracha",
  "sweet-chilli-sauce",
  "taco-seasoning",
  "tamari",
  "tandoori-masala",
  "tartar-sauce",
  "thai-curry-paste",
  "vegetable-stock",
  "wholegrain-mustard",
  "yellow-mustard",
]);

/** Words that stay capitalised mid-sentence. */
const PROPER = new Set(["Cajun", "Dijon", "Japanese", "Thai"]);

const inSentence = (name: string) =>
  name
    .split(" ")
    .map((word) => (PROPER.has(word) ? word : word.toLowerCase()))
    .join(" ");

/**
 * "Check the label on the ketchup." for a gluten-free recipe's footnote, or
 * null when it uses none of GLUTEN_LABEL_CHECK_IDS.
 */
export function labelCheckSentence(
  ingredients: readonly { id: string; name: string }[],
): string | null {
  const names = [
    ...new Set(
      ingredients
        .filter((item) => GLUTEN_LABEL_CHECK_IDS.has(item.id))
        .map((item) => inSentence(item.name)),
    ),
  ];
  if (names.length === 0) return null;
  const list =
    names.length === 1
      ? names[0]
      : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  return `Check the ${names.length === 1 ? "label" : "labels"} on the ${list}.`;
}
