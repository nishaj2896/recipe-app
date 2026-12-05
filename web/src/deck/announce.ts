import type { RecipeCard } from "../api/client";
import { listNames } from "./names";

/** A card as a screen reader hears it: "Aloo Gobi, 67% match, missing cauliflower". */
export function describeCard(card: RecipeCard): string {
  const match =
    card.match_percentage === null
      ? "pantry basics"
      : `${String(Math.round(card.match_percentage))}% match`;
  const missing =
    card.missing_ingredients.length > 0
      ? `missing ${listNames(card.missing_ingredients)}`
      : "nothing missing";
  return `${card.name}, ${match}, ${missing}`;
}

/** What a screen reader is told when a deal's cards appear. */
export function dealMessage(cards: readonly RecipeCard[]): string {
  const [first] = cards;
  if (!first) return "";
  const count = cards.length === 1 ? "1 recipe" : `${String(cards.length)} recipes`;
  return `Your deck has ${count}. First: ${describeCard(first)}.`;
}

/**
 * What a screen reader is told after the deck moves (ADR-0006 rule 11): the
 * recipe's number and description, or what sits after the last one.
 */
export function stepMessage(
  card: RecipeCard | undefined,
  place: number,
  end: string,
): string {
  return card ? `No. ${String(place + 1)}: ${describeCard(card)}.` : end;
}

/** What a screen reader is told when the heart saves or unsaves a recipe. */
export function saveMessage(card: RecipeCard, saved: boolean): string {
  return saved
    ? `Saved ${card.name} to your cookbook.`
    : `Removed ${card.name} from your cookbook.`;
}
