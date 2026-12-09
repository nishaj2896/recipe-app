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
  "achiote-paste",
  "barbecue-sauce",
  "beef-stock",
  "berbere",
  "black-bean-sauce",
  "cajun-seasoning",
  "cayenne-pepper-sauce",
  "chicken-stock",
  "chilli-oil",
  "chipotle-in-adobo",
  "chorizo",
  "everything-bagel-seasoning",
  "fish-masala",
  "fish-stock",
  "green-chutney",
  "green-curry-paste",
  "harissa",
  "hoisin-sauce",
  "hot-sauce",
  "instant-noodles",
  "japanese-worcestershire-sauce",
  "jerk-seasoning",
  "ketchup",
  "kimchi",
  "kitchen-king-masala",
  "lemon-pepper",
  "mango-chutney",
  "massaman-curry-paste",
  "meat-filled-pasta",
  "meat-masala",
  "mixed-vegetable-pickle",
  "morcilla",
  "nam-prik-pao",
  "panang-curry-paste",
  "pasta-sauce",
  "pepperoni",
  "pesto",
  "pizza-sauce",
  "plant-based-mince",
  "salami",
  "salsa",
  "sausages",
  "schezwan-sauce",
  "sriracha",
  "sweet-chilli-sauce",
  "taco-seasoning",
  "tandoori-masala",
  "tartar-sauce",
  "teriyaki-sauce",
  "thai-curry-paste",
  "vegetable-stock",
  "vegetarian-thai-red-curry-paste",
  "worcestershire-sauce",
  "yellow-curry-paste",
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
  glutenFreeOats = false,
): string[] {
  // Gluten from oats alone: gluten-free with gluten-free oats, starred
  // because the recipe page says to use them (ADR-0012 rule 18).
  if (glutenFreeOats && glutenChosen) {
    return freeFromTags(allergens.filter((allergen) => allergen !== "gluten")).map(
      (tag) => (tag === "Gluten-free" ? "Gluten-free *" : tag),
    );
  }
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
  "cayenne-pepper-sauce",
  "chaat-masala",
  "chai-masala",
  "chicken-stock",
  "chilli-garlic-sauce",
  "chinese-five-spice",
  "chipotle-in-adobo",
  "chole-masala",
  "curry-powder",
  "dijon-mustard",
  "fish-masala",
  "fish-sauce",
  "fish-stock",
  "furikake",
  "goda-masala",
  "green-curry-paste",
  "harissa",
  "horseradish-sauce",
  "hot-sauce",
  "japanese-mayonnaise",
  "jerk-seasoning",
  "ketchup",
  "kitchen-king-masala",
  "malvani-masala",
  "massaman-curry-paste",
  "mayonnaise",
  "meat-masala",
  "nam-prik-pao",
  "panang-curry-paste",
  "pasta-sauce",
  "pav-bhaji-masala",
  "pesto",
  "pizza-sauce",
  "ras-el-hanout",
  "rasam-powder",
  "salsa",
  "sambar-powder",
  "shichimi-togarashi",
  "sri-lankan-roasted-curry-powder",
  "sriracha",
  "sweet-chilli-sauce",
  "taco-seasoning",
  "tamari",
  "tandoori-masala",
  "tartar-sauce",
  "thai-curry-paste",
  "vegetable-stock",
  "vegetarian-thai-red-curry-paste",
  "wasabi",
  "wholegrain-mustard",
  "yellow-curry-paste",
  "yellow-mustard",
]);

/** Words that stay capitalised mid-sentence. */
const PROPER = new Set(["Cajun", "Dijon", "Japanese", "Lankan", "Sri", "Thai"]);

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

/**
 * Oats keep gluten, because ordinary oats are milled alongside wheat. A
 * recipe whose only gluten is oats has `gluten_free_oats` (ADR-0012 rule 18):
 * for someone avoiding gluten it counts as gluten-free, made with oats
 * labelled gluten-free. A copy of the API's domain/food_rules.py lists.
 */
export const OAT_IDS: ReadonlySet<string> = new Set([
  "oat-flour",
  "rolled-oats",
  "steel-cut-oats",
]);
export const GLUTEN_FREE_OATS_ID = "gluten-free-oats";
/** Gluten-free oats in a pantry count as these. */
export const GLUTEN_FREE_OATS_STAND_IN_FOR: readonly string[] = [
  "rolled-oats",
  "steel-cut-oats",
];

/** Whether gluten-free oats stand in for this recipe's gluten. */
export function oatsSwap(
  recipe: { gluten_free_oats?: boolean },
  avoidAllergens: readonly Allergen[],
): boolean {
  return recipe.gluten_free_oats === true && avoidAllergens.includes("gluten");
}

/** The recipe's allergens, without gluten when gluten-free oats stand in. */
export function allergensWithSwap(
  recipe: { allergens: readonly Allergen[]; gluten_free_oats?: boolean },
  avoidAllergens: readonly Allergen[],
): Allergen[] {
  return oatsSwap(recipe, avoidAllergens)
    ? recipe.allergens.filter((allergen) => allergen !== "gluten")
    : [...recipe.allergens];
}

/** "Rolled oats" becomes "Gluten-free rolled oats" when the swap applies. */
export function oatName(name: string): string {
  return `Gluten-free ${name.charAt(0).toLowerCase()}${name.slice(1)}`;
}

/** The pantry, with gluten-free oats counting as the oats recipes name. */
export function withOatStandIns(pantry: readonly string[]): string[] {
  return pantry.includes(GLUTEN_FREE_OATS_ID)
    ? [...new Set([...pantry, ...GLUTEN_FREE_OATS_STAND_IN_FOR])]
    : [...pantry];
}

/**
 * The ingredient ids Halal leaves out: a copy of the API's
 * domain/food_rules.py NOT_HALAL_IDS (pork, gelatin, lard, alcohol and the
 * sauces brewed or made with it, animal rennet), for the checks the app runs
 * itself on saved recipes. The deck asks the API. tests/test_web_food_rules.py
 * keeps it equal to the API's; Stovekin's scripts/check-label-list.mjs keeps
 * the phone app's copy, and the two lists below, equal to these.
 */
export const NOT_HALAL_IDS: ReadonlySet<string> = new Set([
  "bacon",
  "beer",
  "brandy",
  "chorizo",
  "dijon-mustard",
  "fondant",
  "gelatin",
  "guanciale",
  "ham",
  "kirsch",
  "lard",
  "meat-filled-pasta",
  "mirin",
  "morcilla",
  "pepperoni",
  "ponzu",
  "pork",
  "pork-belly",
  "pork-liver",
  "prosciutto",
  "red-wine",
  "rennet",
  "rum",
  "sake",
  "salami",
  "sausages",
  "shaoxing-wine",
  "sprinkles",
  "teriyaki-sauce",
  "vodka",
  "white-wine",
  "wholegrain-mustard",
]);

/**
 * What Halal keeps but must be bought halal: the catalog's non-veg meat and
 * poultry and animal fats, plus chicken and beef stock, less
 * NOT_HALAL_IDS. Fish-derived items (fish sauce, oyster sauce) need no
 * halal source and rennet cheeses have their own note. The recipe page names
 * them in its Halal note (ADR-0012 rule 16).
 */
export const HALAL_MEAT_IDS: ReadonlySet<string> = new Set([
  "beef",
  "beef-bones",
  "beef-mince",
  "beef-stock",
  "beef-tallow",
  "chicken",
  "chicken-liver",
  "chicken-mince",
  "chicken-stock",
  "country-chicken",
  "duck",
  "duck-fat",
  "lamb",
  "lamb-mince",
  "mutton",
  "mutton-liver",
  "turkey",
  "veal",
]);

/**
 * Cheeses usually set with rennet, which may be animal rennet: Halal keeps
 * them (rule 16) and the recipe page asks for one labelled vegetarian.
 * Acid-set cheeses (paneer, chhena, ricotta, mascarpone, cream cheese) are
 * not here; cottage cheese is, as most shop-bought cottage cheese uses a
 * little rennet.
 */
export const RENNET_CHEESE_IDS: ReadonlySet<string> = new Set([
  "blue-cheese",
  "brie",
  "burrata",
  "camembert",
  "cheddar",
  "cottage-cheese",
  "emmental",
  "feta",
  "goat-cheese",
  "gouda",
  "gruyere",
  "halloumi",
  "mozzarella",
  "parmesan",
  "pecorino",
  "processed-cheese",
  "queso-fresco",
  "twarog",
]);
