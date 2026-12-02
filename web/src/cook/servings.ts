import { MAX_SERVINGS, MIN_SERVINGS } from "../recipe/scale";

/**
 * The servings in a `?serves=` query, or null when it is missing or out of
 * range: a hand-edited link then shows the recipe at its written size.
 */
export function servingsParam(search: URLSearchParams): number | null {
  const raw = search.get("serves");
  if (raw === null || !/^\d{1,2}$/.test(raw)) return null;
  const servings = Number(raw);
  return servings >= MIN_SERVINGS && servings <= MAX_SERVINGS ? servings : null;
}
