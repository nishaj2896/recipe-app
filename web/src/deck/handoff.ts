import type { RecipeCard } from "../api/client";
import { MOODS } from "../rules/labels";
import type { Course, Mood, MoodPicks } from "../store/device";

/**
 * One place in a deal: a recipe, or the hand-off page between the recipes
 * in the picked mood and the rest (ADR-0012 rule 19).
 * `number` counts recipes only, so the hand-off page never takes a number.
 */
export type Place =
  | { kind: "card"; card: RecipeCard; number: number }
  | { kind: "handoff"; inMood: number };

/**
 * The deal's places in order. The API deals every recipe in the picked mood
 * before any outside it, so the hand-off page goes before the first recipe
 * that is not `in_mood`: first of all when none is, never when all are or
 * no mood was picked. Pages only add to the end and the mood's recipes
 * always come first, so a place never moves as more arrive.
 */
export function placesFor(cards: readonly RecipeCard[], moodPicked: boolean): Place[] {
  const places: Place[] = [];
  let handedOff = !moodPicked;
  cards.forEach((card, i) => {
    // An API from before the field sends none; its moods still filter, so
    // every card it sends is in the mood.
    if (!handedOff && "in_mood" in card && !card.in_mood) {
      places.push({ kind: "handoff", inMood: i });
      handedOff = true;
    }
    places.push({ kind: "card", card, number: i + 1 });
  });
  return places;
}

const DISHES: Record<Course, { one: string; many: string }> = {
  breakfast: { one: "breakfast", many: "breakfasts" },
  "snacks-starters": { one: "snack", many: "snacks" },
  soups: { one: "soup", many: "soups" },
  salads: { one: "salad", many: "salads" },
  mains: { one: "main", many: "mains" },
  "rice-breads": { one: "rice or bread dish", many: "rice and bread dishes" },
  sides: { one: "side", many: "sides" },
  desserts: { one: "dessert", many: "desserts" },
  drinks: { one: "drink", many: "drinks" },
};

/** "side" and "sides" for one picked course; "recipe" otherwise. */
function dishes(courses: readonly Course[]): { one: string; many: string } {
  const only = courses.length === 1 ? courses[0] : undefined;
  return only ? DISHES[only] : { one: "recipe", many: "recipes" };
}

/** "savoury", "spicy or tangy", "spicy, tangy or smoky": any of them. */
export function moodWords(moods: readonly Mood[]): string {
  const words = moods.map((mood) => MOODS[mood].toLowerCase());
  if (words.length <= 1) return words[0] ?? "";
  return `${words.slice(0, -1).join(", ")} or ${words.at(-1) ?? ""}`;
}

/** The hand-off page's words, for `inMood` recipes dealt in the mood. */
export function handoffText(
  mood: Pick<MoodPicks, "moods" | "courses">,
  inMood: number,
): { title: string; message: string; button: string } {
  const feel = moodWords(mood.moods);
  const { one, many } = dishes(mood.courses);
  if (inMood === 0)
    return {
      title: `No ${feel} ${many} for this pantry yet`,
      message: `Nothing you can make right now is ${feel}, so here are your best ${many}, closest match first.`,
      button: `Show my ${many}`,
    };
  return {
    title: `That's every ${feel} ${one}`,
    message:
      inMood === 1
        ? `You've seen the one ${feel} ${one} for this pantry. More ${many} use what you have, in other moods.`
        : `You've seen all ${String(inMood)} ${feel} ${many} for this pantry. More ${many} use what you have, in other moods.`,
    button: "Keep going",
  };
}

/**
 * The mood pill on a card when a mood is picked: the picked moods it has,
 * filled, or its own moods, outlined, so a card past the hand-off shows why
 * it is there. Null with no mood picked, or for a card with no moods.
 */
export function moodPill(
  card: Pick<RecipeCard, "in_mood" | "moods">,
  picked: readonly Mood[],
): { label: string; filled: boolean } | null {
  if (picked.length === 0) return null;
  const shown = card.in_mood
    ? card.moods.filter((mood) => picked.includes(mood))
    : card.moods.slice(0, 2);
  if (shown.length === 0) return null;
  return {
    label: shown.map((mood) => MOODS[mood]).join(" · "),
    filled: card.in_mood,
  };
}
