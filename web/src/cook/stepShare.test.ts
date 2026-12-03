import { describe, expect, it } from "vitest";

import type { RecipeIngredient } from "../api/client";
import { shareAmount, stepShares } from "./stepShare";

const item = (id: string, name: string): RecipeIngredient =>
  ({ id, name, amount: 2, unit: "medium" }) as unknown as RecipeIngredient;

const onion = item("onion", "Onion");
const garlic = item("garlic", "Garlic");
const rice = item("rice", "Rice");
const all = [onion, garlic, rice];

const shareOf = (step: string, ingredient: RecipeIngredient) =>
  stepShares([step], all)[0]?.get(ingredient);

describe("stepShares", () => {
  it("reads a count before the name", () => {
    expect(shareOf("Blend the tomatoes, one of the onions and garlic.", onion)).toEqual({
      kind: "count",
      count: 1,
    });
  });

  it("reads a fraction, with a describing word in between", () => {
    expect(shareOf("Stir in half the chopped onions.", onion)).toMatchObject({
      kind: "fraction",
      fraction: 0.5,
      words: "half of",
    });
  });

  it("shows the total when the count is for each of something", () => {
    expect(shareOf("Press one of the onions into the middle of each.", onion)).toEqual({
      kind: "all",
    });
  });

  it("reads 'another' as one", () => {
    expect(shareOf("Add another onion.", onion)).toEqual({ kind: "count", count: 1 });
  });

  it("reads the rest, the other and some as part", () => {
    expect(shareOf("Slice the other onion.", onion)).toEqual({ kind: "part" });
    expect(shareOf("Add the rest of the garlic.", garlic)).toEqual({ kind: "part" });
    expect(shareOf("Fry a little of the rice to test.", rice)).toEqual({ kind: "part" });
  });

  it("treats a plain mention as all of it", () => {
    expect(shareOf("Fry the onions until golden.", onion)).toEqual({ kind: "all" });
  });

  it("doesn't carry a share across 'and' or another ingredient", () => {
    expect(shareOf("Add half the rice and onions.", onion)).toEqual({ kind: "all" });
    expect(shareOf("Add half the rice onions.", onion)).toEqual({ kind: "all" });
    expect(shareOf("Add half the rice and onions.", rice)).toMatchObject({
      kind: "fraction",
    });
  });

  it("uses the first time the step names the ingredient", () => {
    expect(shareOf("Fry one of the onions, then add the onions.", onion)).toEqual({
      kind: "count",
      count: 1,
    });
  });
});

describe("shareAmount", () => {
  const one = { kind: "count", count: 1 } as const;

  it("shows a count of counted things as 'n of total'", () => {
    expect(shareAmount(one, "2 medium", "medium", 2, 1)).toBe("1 of 2 medium");
  });

  it("scales the count with the servings", () => {
    // A recipe for 2 with "one of the onions" (2 medium), cooked for 4.
    expect(shareAmount(one, "4 medium", "medium", 2, 2)).toBe("2 of 4 medium");
    // Cooked for 3: 1.5 of 3, so the step uses half.
    expect(shareAmount(one, "3 medium", "medium", 2, 1.5)).toBe("half of 3 medium");
    // Cooked for 1: half an onion of the one in all.
    expect(shareAmount(one, "1 medium", "medium", 2, 0.5)).toBe("half of 1 medium");
    // Two of five at a scale that gives no whole number or named fraction.
    expect(shareAmount({ kind: "count", count: 2 }, "4 medium", "medium", 5, 0.8)).toBe(
      "4 medium in all",
    );
  });

  it("falls back to 'in all' when the count can't apply", () => {
    expect(shareAmount(one, "1 medium", "medium", 1, 1)).toBe("1 medium in all");
    expect(shareAmount(one, "400 g", "g", 400, 1)).toBe("400 g in all");
    expect(shareAmount(one, "to taste", null, null, 1)).toBe("to taste in all");
  });

  it("names fractions and parts without doing sums", () => {
    expect(
      shareAmount(
        { kind: "fraction", fraction: 0.5, words: "half of" },
        "2 cups",
        "cup",
        1,
        2,
      ),
    ).toBe("half of 2 cups");
    expect(shareAmount({ kind: "part" }, "2 medium", "medium", 2, 1)).toBe(
      "2 medium in all",
    );
    expect(shareAmount({ kind: "all" }, "2 medium", "medium", 2, 1)).toBe("2 medium");
  });
});
