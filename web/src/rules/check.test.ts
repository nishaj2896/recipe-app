import { breaks, keepsRules } from "./check";

const none = { diet: null, jain: false, avoidAllergens: [], avoidIngredients: [] };
const paneer = {
  diet: "vegetarian" as const,
  jain: true,
  allergens: ["dairy" as const],
  ingredient_ids: ["paneer", "tomato"],
};

test("no rules keep every recipe", () => {
  expect(keepsRules({ ...paneer, diet: "non_veg", jain: false }, none)).toBe(true);
});

test.each([
  ["egg", "vegetarian", true],
  ["vegetarian", "vegetarian", true],
  ["vegan", "vegetarian", false],
  ["vegetarian", "egg", false],
  ["egg", "non_veg", false],
] as const)("a %s diet and a %s recipe: kept is %s", (rule, recipe, kept) => {
  expect(keepsRules({ ...paneer, diet: recipe }, { ...none, diet: rule })).toBe(kept);
});

test("Jain needs a Jain recipe", () => {
  const rules = { ...none, diet: "vegetarian" as const, jain: true };
  expect(keepsRules(paneer, rules)).toBe(true);
  expect(breaks({ ...paneer, jain: false }, rules).jain).toBe(true);
});

test("allergens and avoided ingredients are named", () => {
  expect(
    breaks(paneer, {
      ...none,
      avoidAllergens: ["peanuts", "dairy"],
      avoidIngredients: ["tomato", "onion"],
    }),
  ).toEqual({
    diet: false,
    jain: false,
    allergens: ["dairy"],
    ingredientIds: ["tomato"],
    onionGarlic: [],
    notHalal: [],
  });
});

test("Halal names the pork, alcohol or gelatin it finds, and only when on", () => {
  const recipe = {
    ...paneer,
    diet: "non_veg" as const,
    ingredient_ids: ["bacon", "chicken", "white-wine"],
  };
  expect(keepsRules(recipe, none)).toBe(true);
  expect(breaks(recipe, none).notHalal).toEqual([]);
  expect(keepsRules(recipe, { ...none, halal: true })).toBe(false);
  expect(breaks(recipe, { ...none, halal: true }).notHalal).toEqual([
    "bacon",
    "white-wine",
  ]);
  expect(
    keepsRules({ ...recipe, ingredient_ids: ["chicken"] }, { ...none, halal: true }),
  ).toBe(true);
});

test("No onion, garlic names every allium and ready-made item it finds", () => {
  const recipe = {
    ...paneer,
    ingredient_ids: ["paneer", "onion", "ginger-garlic-paste"],
  };
  expect(breaks(recipe, { ...none, noOnionGarlic: true }).onionGarlic).toEqual([
    "onion",
    "ginger-garlic-paste",
  ]);
  expect(keepsRules(recipe, { ...none, noOnionGarlic: true })).toBe(false);
  expect(keepsRules(recipe, none)).toBe(true);
});
