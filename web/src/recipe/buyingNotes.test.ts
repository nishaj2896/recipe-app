import { describe, expect, it } from "vitest";

import { andList, halalBuying, needsPeanutFreeOil } from "./buyingNotes";

const quesadilla = [
  { id: "chicken", name: "Chicken" },
  { id: "cheddar", name: "Cheddar" },
  { id: "oil", name: "Oil" },
  { id: "paneer", name: "Paneer" },
];

describe("halalBuying", () => {
  it("names the meat and the rennet cheeses when Halal is on", () => {
    expect(halalBuying(quesadilla, true)).toEqual({
      meats: ["Chicken"],
      cheeses: ["Cheddar"],
    });
  });

  it("says nothing when Halal is off, or for acid-set cheese and veg", () => {
    expect(halalBuying(quesadilla, false)).toBeNull();
    expect(halalBuying([{ id: "paneer", name: "Paneer" }], true)).toBeNull();
  });
});

describe("needsPeanutFreeOil", () => {
  it("asks for a peanut-free oil only when peanuts are avoided and the oil is plain", () => {
    expect(needsPeanutFreeOil(["oil"], ["peanuts"])).toBe(true);
    expect(needsPeanutFreeOil(["oil"], ["tree-nuts"])).toBe(false);
    expect(needsPeanutFreeOil(["olive-oil"], ["peanuts"])).toBe(false);
  });
});

describe("andList", () => {
  it("joins names the way a sentence does", () => {
    expect(andList(["Chicken"])).toBe("chicken");
    expect(andList(["Beef", "Lamb", "Chicken stock"])).toBe(
      "beef, lamb and chicken stock",
    );
  });
});
