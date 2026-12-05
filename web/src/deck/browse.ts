import type { Direction } from "./swipe";

/**
 * Browsing the deck (ADR-0006 rule 11): a sideways swipe only moves between
 * recipes, never saves or hides one, so no recipe is lost. Swipe left for
 * the next recipe and right to go back, as in a phone's photo gallery. The
 * place after the last recipe is the closing page, so `index` runs from 0
 * to `count`. The Stovekin app has the same rules in its deck/browse.ts.
 */
export type Step = "next" | "back";

/** Which way a committed swipe moves. */
export function stepFor(direction: Direction): Step {
  return direction === "left" ? "next" : "back";
}

/** Whether there is somewhere to go: back stops at the first recipe, next at the closing page. */
export function canStep(step: Step, index: number, count: number): boolean {
  return step === "next" ? index < count : index > 0;
}

/** Where a step lands, held between the first recipe and the closing page. */
export function stepped(index: number, step: Step, count: number): number {
  return canStep(step, index, count) ? index + (step === "next" ? 1 : -1) : index;
}

/** Past an edge the card gives only this share of the drag... */
export const EDGE_GIVE = 0.25;
/** ...and never more than this many pixels, then springs back. */
export const EDGE_MAX = 48;

/**
 * Where the card sits for a sideways drag `offset` (right is positive). A
 * drag toward a recipe that isn't there (back from the first) gives a
 * little and stops, so the edge is felt rather than hit.
 */
export function edgeResist(offset: number, canBack: boolean, canNext: boolean): number {
  const blocked = offset > 0 ? !canBack : offset < 0 ? !canNext : false;
  if (!blocked) return offset;
  return Math.sign(offset) * Math.min(EDGE_MAX, Math.abs(offset) * EDGE_GIVE);
}

/** Whether to fetch the next page: this few recipes or fewer are left ahead. */
export function needsMore(index: number, count: number, refillAt: number): boolean {
  return count - index <= refillAt;
}

/** What sits in the place after the last recipe loaded so far. */
export type EndFace = "closing" | "loading" | "error";

/**
 * The place after the last loaded recipe always exists, so a left swipe
 * there is never a silent dead end: the closing page once the deal is all
 * in, the reason and Try again when the next page failed, else a note
 * while it loads (it turns into the next recipe when the page arrives).
 */
export function endFace(deal: { hasNextPage: boolean; failed: boolean }): EndFace {
  if (deal.failed) return "error";
  return deal.hasNextPage ? "loading" : "closing";
}
