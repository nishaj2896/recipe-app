import type { Allergen, Diet } from "../store/device";
import { HALAL_MEAT_IDS, RENNET_CHEESE_IDS } from "../rules/freeFrom";

/** The plain oil ingredient: no single oil, so the cook picks one. */
export const PLAIN_OIL_ID = "oil";

interface Named {
  id: string;
  name: string;
}

/**
 * What a halal cook must buy with care (ADR-0012 rule 16): the
 * meat, which must be halal, and cheeses usually set with rennet, which may
 * be animal rennet. Null when Halal is off or nothing needs care.
 */
export function halalBuying(
  ingredients: readonly Named[],
  halal: boolean,
): { meats: string[]; cheeses: string[] } | null {
  if (!halal) return null;
  const meats = ingredients
    .filter((item) => HALAL_MEAT_IDS.has(item.id))
    .map((item) => item.name);
  const cheeses = ingredients
    .filter((item) => RENNET_CHEESE_IDS.has(item.id))
    .map((item) => item.name);
  return meats.length > 0 || cheeses.length > 0 ? { meats, cheeses } : null;
}

/**
 * Cheeses a vegetarian or Jain cook should check (recipe-app ADR-0012 rule
 * 16, amended 8 Dec 2026): the catalog keeps these cheeses vegetarian and
 * Jain, but some are set with animal rennet. Null for any diet or non-veg,
 * when Halal is on (its note already says it), or with no such cheese.
 */
export function vegRennetNote(
  ingredients: readonly Named[],
  diet: Diet | null,
  jain: boolean,
  halal: boolean,
): { label: "Jain" | "Vegetarian"; cheeses: string[] } | null {
  if (diet === null || diet === "non_veg" || halal) return null;
  const cheeses = ingredients
    .filter((item) => RENNET_CHEESE_IDS.has(item.id))
    .map((item) => item.name);
  return cheeses.length > 0 ? { label: jain ? "Jain" : "Vegetarian", cheeses } : null;
}

/**
 * Whether to say "use a peanut-free oil": the cook avoids peanuts and the
 * recipe leaves the oil to them. Groundnut oil is its own ingredient, tagged
 * peanuts, so a recipe naming it is already hidden (recipe-app ADR-0012).
 */
export function needsPeanutFreeOil(
  ingredientIds: readonly string[],
  avoidAllergens: readonly Allergen[],
): boolean {
  return avoidAllergens.includes("peanuts") && ingredientIds.includes(PLAIN_OIL_ID);
}

/** "chicken", "chicken and cheddar", "beef, lamb and chicken stock". */
export function andList(names: readonly string[]): string {
  const lower = names.map((name) => name.toLowerCase());
  if (lower.length <= 1) return lower.join("");
  return `${lower.slice(0, -1).join(", ")} and ${lower.at(-1) ?? ""}`;
}

/** " Some cheddar is made…" or " Some cheddar and parmesan are made…". */
export function rennetSentence(cheeses: readonly string[]): string {
  if (cheeses.length === 0) return "";
  const many = cheeses.length > 1;
  return ` Some ${andList(cheeses)} ${many ? "are" : "is"} made with animal rennet: pick ${
    many ? "ones" : "one"
  } labelled vegetarian.`;
}
