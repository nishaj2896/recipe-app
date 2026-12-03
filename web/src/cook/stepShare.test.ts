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
  it("shows a count of counted things as 'n of total'", () => {
    expect(shareAmount({ kind: "count", count: 1 }, "2 medium", "medium")).toBe(
      "1 of 2 medium",
    );
  });

  it("falls back to 'in all' when the count can't apply", () => {
    expect(shareAmount({ kind: "count", count: 1 }, "1 medium", "medium")).toBe(
      "1 medium in all",
    );
    expect(shareAmount({ kind: "count", count: 1 }, "400 g", "g")).toBe("400 g in all");
  });

  it("names fractions and parts without doing sums", () => {
    expect(
      shareAmount({ kind: "fraction", fraction: 0.5, words: "half of" }, "2 cups", "cup"),
    ).toBe("half of 2 cups");
    expect(shareAmount({ kind: "part" }, "2 medium", "medium")).toBe("2 medium in all");
    expect(shareAmount({ kind: "all" }, "2 medium", "medium")).toBe("2 medium");
  });
});
