import type { components } from "../api/schema";
import { timeLimits } from "../rules/labels";
import type { DeviceData, MoodPicks } from "../store/device";

export type FullSearchRequest = components["schemas"]["SearchRequest"];
/**
 * The on/off food rules are left out when off (ADR-0020 rules 7 and 9,
 * ADR-0012 rule 15), so they are optional here though the API gives them
 * defaults.
 */
type OnOffRule =
  | "high_protein"
  | "high_fibre"
  | "no_onion_garlic"
  | "lighter_carbs"
  | "iron_rich"
  | "halal";
export type SearchRequest = Omit<FullSearchRequest, OnOffRule> &
  Partial<Pick<FullSearchRequest, OnOffRule>>;

/** Cards in one deck: the most the API deals at once. */
export const DECK_SIZE = 20;
/** The most pantry ids one search accepts. */
export const MAX_INGREDIENTS = 50;
/** The most out-of-stock staples one search accepts. */
export const MAX_EXCLUDED_STAPLES = 100;
/** The most avoided ingredients one search accepts. */
export const MAX_AVOIDED_INGREDIENTS = 50;

/**
 * The search for this device's pantry, food rules and the given mood picks,
 * or null when the pantry is empty. The mood is passed in, not read from the
 * device, because "Show more?" deals with fewer picks than were saved.
 *
 * Every saved id is sent, even ones the catalog no longer lists: ids are
 * never reused or deleted, so the API reports retired ones under
 * `ignored_ingredients` instead of refusing them (ADR-0006 rule 5).
 */
/**
 * The pantry ids to send, at most `MAX_INGREDIENTS`, in pantry order. Past
 * the limit, staples go first, oldest first: the API assumes a staple
 * anyway, so a staple must never push out an ingredient the cook has
 * (ADR-0002 rule 11). Then the oldest of the rest go, so the newest
 * additions win. A pantry of only staples still sends them, since a search
 * needs at least one id.
 */
export function pantryIds(
  pantry: readonly string[],
  staples: ReadonlySet<string>,
): string[] {
  let drop = pantry.length - MAX_INGREDIENTS;
  if (drop <= 0) return [...pantry];
  const dropped = new Set<number>();
  pantry.forEach((id, index) => {
    if (drop > 0 && staples.has(id)) {
      dropped.add(index);
      drop -= 1;
    }
  });
  const kept = pantry.filter((_, index) => !dropped.has(index));
  return kept.slice(-MAX_INGREDIENTS);
}

export function searchFor(
  device: Pick<
    DeviceData,
    | "pantry"
    | "outOfStaples"
    | "diet"
    | "jain"
    | "avoidAllergens"
    | "avoidIngredients"
    | "highProteinOnly"
    | "highFibreOnly"
    | "noOnionGarlic"
    | "halal"
    | "lighterCarbsOnly"
    | "ironRichOnly"
  >,
  mood: MoodPicks,
  staples: ReadonlySet<string> = new Set(),
): SearchRequest | null {
  if (device.pantry.length === 0) return null;
  return {
    limit: DECK_SIZE,
    // Past the limit, staples go first, then the oldest additions.
    ingredient_ids: pantryIds(device.pantry, staples),
    excluded_staples: device.outOfStaples.slice(-MAX_EXCLUDED_STAPLES),
    // Moving through the deck never hides a recipe (ADR-0006 rule 11), so
    // none is hidden from a deal, including ones hidden before that rule.
    hidden_recipe_ids: [],
    // The food rules (ADR-0012 rule 4). Jain needs a veg diet, which the
    // food rules screen always sets with it.
    diet: device.diet,
    jain: device.jain,
    avoid_allergens: device.avoidAllergens,
    avoid_ingredient_ids: device.avoidIngredients.slice(-MAX_AVOIDED_INGREDIENTS),
    // The badge food rules (ADR-0020 rule 7).
    // Sent only when on, so a request with both off is the same as before the
    // filters existed and works against an API that doesn't know them yet.
    ...(device.highProteinOnly ? { high_protein: true } : {}),
    ...(device.highFibreOnly ? { high_fibre: true } : {}),
    // No onion/garlic, Lighter on carbs and Iron-rich (ADR-0012 rule 15,
    // ADR-0020 rule 9), likewise sent only when on.
    ...(device.noOnionGarlic ? { no_onion_garlic: true } : {}),
    ...(device.halal ? { halal: true } : {}),
    ...(device.lighterCarbsOnly ? { lighter_carbs: true } : {}),
    ...(device.ironRichOnly ? { iron_rich: true } : {}),
    // The mood screen (rule 5).
    ...timeLimits(mood.time),
    courses: mood.courses,
    moods: mood.moods,
    weather: mood.weather,
  };
}
