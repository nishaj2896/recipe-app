import type { Allergen } from "../store/device";
import {
  allergensWithSwap,
  cardFreeFromTags,
  FREE_FROM,
  freeFromTags,
  isFreeFrom,
  labelCheckSentence,
  MORE_ALLERGENS,
  oatName,
  toggleFreeFrom,
  withOatStandIns,
} from "./freeFrom";

const tile = (id: string) => {
  const found = FREE_FROM.find((item) => item.id === id);
  if (!found) throw new Error(id);
  return found;
};
const none = { avoidAllergens: [] as const, noOnionGarlic: false };

describe("Free from tiles", () => {
  it("Nut-free turns on both nut allergens and off again", () => {
    const on = toggleFreeFrom(tile("nuts"), { ...none, avoidAllergens: ["soy"] });
    expect(on.avoidAllergens).toEqual(["soy", "peanuts", "tree-nuts"]);
    expect(toggleFreeFrom(tile("nuts"), on).avoidAllergens).toEqual(["soy"]);
  });
  it("shows on for a lone nut allergen saved before the tiles", () => {
    expect(isFreeFrom(tile("nuts"), { ...none, avoidAllergens: ["peanuts"] })).toBe(true);
  });
  it("No onion, garlic is its own flag", () => {
    expect(toggleFreeFrom(tile("onion-garlic"), none)).toEqual({
      ...none,
      noOnionGarlic: true,
    });
  });
  it("leaves nine allergens for the more pills", () => {
    expect(MORE_ALLERGENS).toEqual([
      "soy",
      "sesame",
      "fish",
      "crustaceans",
      "molluscs",
      "mustard",
      "celery",
      "sulphites",
      "lupin",
    ]);
  });
});

describe("freeFromTags", () => {
  it("tags only what the allergens back", () => {
    expect(freeFromTags([])).toEqual(["Gluten-free", "Dairy-free"]);
    expect(freeFromTags(["gluten"])).toEqual(["Dairy-free"]);
    expect(freeFromTags(["gluten", "dairy", "soy"])).toEqual([]);
  });
});

describe("cardFreeFromTags", () => {
  it("drops Gluten-free on a card when the recipe uses hing", () => {
    expect(cardFreeFromTags([], ["cumin-seeds", "asafoetida"])).toEqual(["Dairy-free"]);
    expect(cardFreeFromTags([], ["cumin-seeds"])).toEqual(["Gluten-free", "Dairy-free"]);
  });
});

describe("labelCheckSentence", () => {
  it("leaves everyday spices alone", () => {
    expect(
      labelCheckSentence([
        { id: "garam-masala", name: "Garam masala" },
        { id: "red-chilli-powder", name: "Red chilli powder" },
        { id: "ginger-garlic-paste", name: "Ginger garlic paste" },
      ]),
    ).toBeNull();
  });

  it("names a blended masala", () => {
    expect(labelCheckSentence([{ id: "sambar-powder", name: "Sambar powder" }])).toBe(
      "Check the label on the sambar powder.",
    );
  });

  it("names the shop-bought items to check", () => {
    expect(labelCheckSentence([{ id: "ketchup", name: "Ketchup" }])).toBe(
      "Check the label on the ketchup.",
    );
    expect(
      labelCheckSentence([
        { id: "chicken-stock", name: "Chicken stock" },
        { id: "thai-curry-paste", name: "Thai curry paste" },
        { id: "fish-sauce", name: "Fish sauce" },
      ]),
    ).toBe("Check the labels on the chicken stock, Thai curry paste and fish sauce.");
  });
});

describe("cardFreeFromTags with hing", () => {
  it("drops Gluten-free unless the user chose it, then stars it", () => {
    expect(cardFreeFromTags([], ["asafoetida"])).toEqual(["Dairy-free"]);
    expect(cardFreeFromTags([], ["asafoetida"], true)).toEqual([
      "Gluten-free *",
      "Dairy-free",
    ]);
  });
});

describe("gluten-free oats", () => {
  it("drops gluten only for someone avoiding it", () => {
    const oats = { allergens: ["gluten", "dairy"] as Allergen[], gluten_free_oats: true };
    expect(allergensWithSwap(oats, ["gluten"])).toEqual(["dairy"]);
    expect(allergensWithSwap(oats, [])).toEqual(["gluten", "dairy"]);
    expect(allergensWithSwap({ ...oats, gluten_free_oats: false }, ["gluten"])).toEqual([
      "gluten",
      "dairy",
    ]);
  });

  it("stars Gluten-free on the card only when chosen", () => {
    expect(cardFreeFromTags(["gluten"], ["rolled-oats"], true, true)).toEqual([
      "Gluten-free *",
      "Dairy-free",
    ]);
    expect(cardFreeFromTags(["gluten"], ["rolled-oats"], false, true)).toEqual([
      "Dairy-free",
    ]);
  });

  it("names the oats and counts gluten-free oats in the pantry", () => {
    expect(oatName("Rolled oats")).toBe("Gluten-free rolled oats");
    expect(withOatStandIns(["gluten-free-oats"])).toEqual([
      "gluten-free-oats",
      "rolled-oats",
      "steel-cut-oats",
    ]);
    expect(withOatStandIns(["milk"])).toEqual(["milk"]);
  });
});
