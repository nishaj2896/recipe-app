import { nutritionBoxes } from "./boxes";

const nutrition = {
  kcal: 340,
  protein_g: 9.7,
  carbs_g: 66,
  fat_g: 4.4,
  fibre_g: 4,
  sugar_g: 8.5,
  badges: [],
};

describe("nutritionBoxes", () => {
  it("puts protein, fibre and calories first, then carbs, fat and sugar", () => {
    expect(
      nutritionBoxes(nutrition, true).map((box) => `${box.value} ${box.label}`),
    ).toEqual([
      "9.7 g Protein",
      "4 g Fibre",
      "340 kcal",
      "66 g Carbs",
      "4.4 g Fat",
      "8.5 g Sugar",
    ]);
  });
  it("leaves calories out when they are hidden", () => {
    expect(nutritionBoxes(nutrition, false).map((box) => box.label)).toEqual([
      "Protein",
      "Fibre",
      "Carbs",
      "Fat",
      "Sugar",
    ]);
  });
});
