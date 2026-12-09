import { describe, expect, it } from "vitest";

import { changesOf, parseAmount } from "./editModel";
import type { RecipeDocument } from "./types";

describe("parseAmount", () => {
  it.each([
    ["1", 1],
    ["1.5", 1.5],
    ["1½", 1.5],
    ["⅓", 0.33],
    ["1 1/2", 1.5],
    ["1/3", 0.33],
    ["to taste", "to taste"],
    ["", undefined],
  ])("reads %s", (text, expected) => {
    expect(parseAmount(text)).toBe(expected);
  });

  it.each(["abc", "0", "1/0", "-2", "1..2"])("refuses %s", (text) => {
    expect(parseAmount(text)).toBeNull();
  });
});

describe("changesOf", () => {
  const before: RecipeDocument = {
    id: "r",
    name: "Carrot Poriyal",
    cook_minutes: 10,
    moods: ["savoury"],
    ingredients: [
      { id: "carrot", amount: 4, unit: "medium" },
      { id: "green-chillies", amount: 2, unit: "piece" },
      { id: "ghee", amount: 1, unit: "tbsp" },
    ],
    steps: ["One.", "Two.", "Three."],
  };
  const names = { carrot: "Carrot", "green-chillies": "Green chillies", ghee: "Ghee" };

  it("lists what moved, in the editor's words", () => {
    const after: RecipeDocument = {
      ...before,
      cook_minutes: 12,
      moods: ["savoury", "light"],
      ingredients: [
        { id: "carrot", amount: 4, unit: "medium" },
        { id: "green-chillies", amount: 1, unit: "piece" },
        { id: "lemon-juice", amount: 1, unit: "tsp" },
      ],
      steps: ["One!", "Two.", "Three!"],
    };
    expect(changesOf(before, after, { ...names, "lemon-juice": "Lemon juice" })).toEqual([
      { kind: "changed", text: "Cook 10 m → 12 m" },
      { kind: "added", text: "Light" },
      { kind: "changed", text: "Green chillies 2 piece → 1 piece" },
      { kind: "added", text: "Lemon juice 1 tsp" },
      { kind: "removed", text: "Ghee" },
      { kind: "changed", text: "Steps 1 and 3" },
    ]);
  });

  it("finds nothing in an untouched draft", () => {
    expect(changesOf(before, structuredClone(before), names)).toEqual([]);
  });

  it("notices a reorder", () => {
    const after = { ...before, ingredients: [...(before.ingredients ?? [])].reverse() };
    expect(changesOf(before, after, names)).toEqual([
      { kind: "changed", text: "Ingredient order" },
    ]);
  });
});
