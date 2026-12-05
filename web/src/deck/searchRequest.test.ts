import { emptyDevice, MAX_HIDDEN, noMood } from "../store/device";
import {
  MAX_AVOIDED_INGREDIENTS,
  MAX_INGREDIENTS,
  pantryIds,
  searchFor,
} from "./searchRequest";

const ids = (count: number, prefix: string) =>
  Array.from({ length: count }, (_, index) => `${prefix}-${String(index)}`);

test("an empty pantry has nothing to search for", () => {
  expect(searchFor(emptyDevice, noMood)).toBeNull();
});

test("past the API's limits the newest ingredients and avoids are sent, and never a hidden list", () => {
  // A device that hid recipes before browsing replaced skipping still deals them.
  const device = {
    ...emptyDevice,
    pantry: ids(MAX_INGREDIENTS + 5, "ingredient"),
    hidden: ids(MAX_HIDDEN, "recipe"),
  };
  const search = searchFor(
    { ...device, avoidIngredients: ids(MAX_AVOIDED_INGREDIENTS + 1, "avoid") },
    noMood,
  );

  expect(search?.ingredient_ids).toHaveLength(MAX_INGREDIENTS);
  expect(search?.ingredient_ids[0]).toBe("ingredient-5");
  expect(search?.hidden_recipe_ids).toEqual([]);
  expect(search?.avoid_ingredient_ids).toHaveLength(MAX_AVOIDED_INGREDIENTS);
  expect(search?.avoid_ingredient_ids[0]).toBe("avoid-1");
});

test("the food rules and the mood picks go with the search", () => {
  const search = searchFor(
    {
      ...emptyDevice,
      pantry: ["paneer"],
      diet: "vegetarian",
      jain: true,
      avoidAllergens: ["peanuts"],
      avoidIngredients: ["coconut"],
    },
    { courses: ["mains"], time: "30", moods: ["spicy"], weather: ["warming"] },
  );

  expect(search).toMatchObject({
    diet: "vegetarian",
    jain: true,
    avoid_allergens: ["peanuts"],
    avoid_ingredient_ids: ["coconut"],
    min_total_minutes: null,
    max_total_minutes: 30,
    courses: ["mains"],
    moods: ["spicy"],
    weather: ["warming"],
  });
});

test.each([
  ["any", null, null],
  ["15", null, 15],
  ["60", null, 60],
  ["over-60", 61, null],
] as const)("the time choice %s sends min %s and max %s", (time, min, max) => {
  const search = searchFor({ ...emptyDevice, pantry: ["paneer"] }, { ...noMood, time });

  expect(search).toMatchObject({ min_total_minutes: min, max_total_minutes: max });
});

test("the on/off food rules are sent only when on", () => {
  const off = searchFor({ ...emptyDevice, pantry: ["paneer"] }, noMood);
  for (const key of [
    "high_protein",
    "high_fibre",
    "no_onion_garlic",
    "lighter_carbs",
    "iron_rich",
    "halal",
  ])
    expect(off).not.toHaveProperty(key);

  const on = searchFor(
    {
      ...emptyDevice,
      pantry: ["paneer"],
      noOnionGarlic: true,
      lighterCarbsOnly: true,
      ironRichOnly: true,
    },
    noMood,
  );
  expect(on).toMatchObject({
    no_onion_garlic: true,
    lighter_carbs: true,
    iron_rich: true,
  });
  expect(on).not.toHaveProperty("high_protein");
});

test("past the limit, staples go before any ingredient the cook has", () => {
  const core = ids(MAX_INGREDIENTS, "core");
  const pantry = ["onion", ...core.slice(0, 10), "garlic", ...core.slice(10)];
  const sent = pantryIds(pantry, new Set(["onion", "garlic"]));
  expect(sent).toEqual(core);
});

test("a staple is sent while there is room, in pantry order", () => {
  expect(pantryIds(["potato", "onion", "milk"], new Set(["onion"]))).toEqual([
    "potato",
    "onion",
    "milk",
  ]);
});

test("a pantry of only staples still sends them", () => {
  const staples = ids(MAX_INGREDIENTS + 2, "staple");
  expect(pantryIds(staples, new Set(staples))).toEqual(staples.slice(2));
});

test("the search sends core ingredients over staples", () => {
  const core = ids(MAX_INGREDIENTS, "core");
  const request = searchFor(
    { ...emptyDevice, pantry: ["onion", ...core] },
    noMood,
    new Set(["onion"]),
  );
  expect(request?.ingredient_ids).toEqual(core);
});
