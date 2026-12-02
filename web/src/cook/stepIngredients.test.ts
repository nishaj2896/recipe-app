import type { RecipeIngredient } from "../api/client";
import { namedInNoStep, stepIngredients } from "./stepIngredients";

const item = (id: string, name: string): RecipeIngredient => ({
  id,
  name,
  amount: 1,
  unit: "piece",
});

const INGREDIENTS = [
  item("potato", "Potato"),
  item("sweet-potato", "Sweet potato"),
  item("brinjal", "Brinjal"),
  item("oil", "Oil"),
  item("birds-eye-chillies", "Bird's eye chillies"),
  item("salt", "Salt"),
];
const CATALOG = [{ id: "brinjal", search_terms: ["aubergine", "eggplant"] }];

const names = (step: string) =>
  stepIngredients([step], INGREDIENTS, CATALOG)[0]?.map((found) => found.id);

test("a step lists the ingredients it names, in the order named", () => {
  expect(names("Fry the aubergine in the oil, then add the sweet potatoes.")).toEqual([
    "brinjal",
    "oil",
    "sweet-potato",
  ]);
});

test("whole words only, and the longest name wins", () => {
  expect(names("Boil the potatoes.")).toEqual(["potato"]);
  expect(names("Bring to a boil.")).toEqual([]);
  expect(names("Slit the bird's eye chillies.")).toEqual(["birds-eye-chillies"]);
});

test("ingredients no step names are reported", () => {
  const steps = ["Boil the potatoes.", "Season with salt."];
  expect(namedInNoStep(steps, INGREDIENTS, CATALOG).map((found) => found.id)).toEqual([
    "sweet-potato",
    "brinjal",
    "oil",
    "birds-eye-chillies",
  ]);
});
