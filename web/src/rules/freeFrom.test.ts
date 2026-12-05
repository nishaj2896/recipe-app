import {
  cardFreeFromTags,
  FREE_FROM,
  freeFromTags,
  isFreeFrom,
  MORE_ALLERGENS,
  toggleFreeFrom,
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
