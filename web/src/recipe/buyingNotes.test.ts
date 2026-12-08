import { describe, expect, it } from "vitest";

import {
  andList,
  halalBuying,
  needsPeanutFreeOil,
  rennetSentence,
  vegRennetNote,
} from "./buyingNotes";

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

describe("vegRennetNote", () => {
  it("names the rennet cheeses for a vegetarian, egg or Jain cook", () => {
    expect(vegRennetNote(quesadilla, "vegetarian", false, false)).toEqual({
      label: "Vegetarian",
      cheeses: ["Cheddar"],
    });
    expect(vegRennetNote(quesadilla, "egg", false, false)?.label).toBe("Vegetarian");
    expect(vegRennetNote(quesadilla, "vegetarian", true, false)?.label).toBe("Jain");
  });

  it("says nothing for any diet, non-veg, with Halal on, or for paneer", () => {
    expect(vegRennetNote(quesadilla, null, false, false)).toBeNull();
    expect(vegRennetNote(quesadilla, "non_veg", false, false)).toBeNull();
    expect(vegRennetNote(quesadilla, "vegetarian", true, true)).toBeNull();
    expect(
      vegRennetNote([{ id: "paneer", name: "Paneer" }], "vegetarian", false, false),
    ).toBeNull();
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

describe("rennetSentence", () => {
  it("agrees with one cheese or many, and says nothing for none", () => {
    expect(rennetSentence(["Cheddar"])).toBe(
      " Some cheddar is made with animal rennet: pick one labelled vegetarian.",
    );
    expect(rennetSentence(["Cheddar", "Parmesan"])).toBe(
      " Some cheddar and parmesan are made with animal rennet: pick ones labelled vegetarian.",
    );
    expect(rennetSentence([])).toBe("");
  });
});

describe("halalBuying, animal fats", () => {
  it("asks for halal beef tallow and duck fat", () => {
    expect(
      halalBuying(
        [
          { id: "beef-tallow", name: "Beef tallow" },
          { id: "duck-fat", name: "Duck fat" },
        ],
        true,
      ),
    ).toEqual({ meats: ["Beef tallow", "Duck fat"], cheeses: [] });
  });
});
