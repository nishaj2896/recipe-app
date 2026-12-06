import { describe, expect, it } from "vitest";

import type { RecipeCard } from "../api/client";
import { handoffText, moodPill, moodWords, placesFor } from "./handoff";

/** Only what placesFor reads; the rest of a card doesn't matter here. */
const card = (id: string, inMood: boolean) => ({ id, in_mood: inMood }) as RecipeCard;

const kinds = (cards: RecipeCard[], moodPicked: boolean) =>
  placesFor(cards, moodPicked).map((place) =>
    place.kind === "card"
      ? `${place.card.id}#${String(place.number)}`
      : `handoff:${String(place.inMood)}`,
  );

describe("placesFor", () => {
  it("puts the hand-off before the first recipe outside the mood", () => {
    expect(kinds([card("a", true), card("b", true), card("c", false)], true)).toEqual([
      "a#1",
      "b#2",
      "handoff:2",
      "c#3",
    ]);
  });

  it("opens with the hand-off when nothing is in the mood", () => {
    expect(kinds([card("a", false), card("b", false)], true)).toEqual([
      "handoff:0",
      "a#1",
      "b#2",
    ]);
  });

  it("has no hand-off when every recipe is in the mood, or no mood is picked", () => {
    expect(kinds([card("a", true)], true)).toEqual(["a#1"]);
    expect(kinds([card("a", false), card("b", false)], false)).toEqual(["a#1", "b#2"]);
    expect(kinds([], true)).toEqual([]);
  });

  it("has no hand-off for cards from an API without the field", () => {
    expect(kinds([{ id: "a" } as RecipeCard], true)).toEqual(["a#1"]);
  });

  it("keeps every earlier place when a page adds recipes", () => {
    const first = [card("a", true), card("b", true)];
    const more = [...first, card("c", true), card("d", false)];
    expect(kinds(more, true).slice(0, 2)).toEqual(kinds(first, true));
  });
});

describe("handoffText", () => {
  it("names the mood and the one picked course", () => {
    expect(handoffText({ moods: ["savoury"], courses: ["sides"] }, 21)).toEqual({
      title: "That's every savoury side",
      message:
        "You've seen all 21 savoury sides for this pantry. More sides use what you have, in other moods.",
      button: "Keep going",
    });
  });

  it("says recipes for no course or several, and the one recipe", () => {
    expect(handoffText({ moods: ["spicy", "tangy"], courses: [] }, 1).message).toBe(
      "You've seen the one spicy or tangy recipe for this pantry. More recipes use what you have, in other moods.",
    );
    expect(handoffText({ moods: ["smoky"], courses: ["mains", "sides"] }, 3).title).toBe(
      "That's every smoky recipe",
    );
  });

  it("says so when nothing is in the mood", () => {
    expect(handoffText({ moods: ["smoky"], courses: ["sides"] }, 0)).toEqual({
      title: "No smoky sides for this pantry yet",
      message:
        "Nothing you can make right now is smoky, so here are your best sides, closest match first.",
      button: "Show my sides",
    });
  });
});

describe("moodWords", () => {
  it("joins any of them with or", () => {
    expect(moodWords(["fresh-herby"])).toBe("fresh and herby");
    expect(moodWords(["spicy", "tangy", "smoky"])).toBe("spicy, tangy or smoky");
  });
});

describe("moodPill", () => {
  it("fills the picked moods a recipe in the mood has", () => {
    expect(moodPill({ in_mood: true, moods: ["light", "savoury"] }, ["savoury"])).toEqual(
      {
        label: "Savoury",
        filled: true,
      },
    );
  });

  it("outlines up to two of its own moods past the hand-off", () => {
    expect(
      moodPill({ in_mood: false, moods: ["creamy", "tangy", "light"] }, ["savoury"]),
    ).toEqual({
      label: "Creamy · Tangy",
      filled: false,
    });
  });

  it("shows nothing with no mood picked", () => {
    expect(moodPill({ in_mood: false, moods: ["creamy"] }, [])).toBeNull();
  });
});
