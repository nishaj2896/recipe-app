import {
  badgeMoves,
  documentChanges,
  filterCatalog,
  looserGroups,
  range,
  rangeText,
  withNutrients,
} from "./ingredientModel";
import type { AffectedRecipe, CatalogRow, IngredientDocument } from "./types";

const row = (id: string, name: string, extra: Partial<CatalogRow> = {}): CatalogRow => ({
  id,
  name,
  search_terms: [],
  category: { id: "spices", name: "Spices" },
  ingredient_class: "S",
  kind: null,
  diet: "vegan",
  jain: true,
  allergens: [],
  nutrition: "usda",
  photo: null,
  used_in: 1,
  retired: false,
  published_version: 1,
  draft_version: null,
  draft_status: null,
  ...extra,
});

const affected = (id: string, extra: Partial<AffectedRecipe> = {}): AffectedRecipe => ({
  id,
  name: id,
  ingredients: ["ghee"],
  looser: [],
  stricter: [],
  notes: [],
  nutrition: {},
  ...extra,
});

const paneer: IngredientDocument = {
  ingredient: {
    id: "paneer",
    name: "Paneer",
    class: "A",
    diet: "vegetarian",
    category: "dairy-and-eggs",
    search_terms: ["panir"],
    allergens: ["dairy"],
  },
  nutrients: [{ id: "paneer", kcal: 299, protein_g: 18.1, state: "as-sold" }],
  weights: [{ id: "paneer", unit: "cup", grams: 150 }],
};

describe("the catalog filters", () => {
  const rows = [
    row("asafoetida", "Asafoetida", { search_terms: ["hing"] }),
    row("paneer", "Paneer", {
      search_terms: ["pánir"],
      allergens: ["dairy"],
      nutrition: "closest",
      photo: "abc",
    }),
    row("salt", "Salt", { nutrition: "none" }),
  ];

  it("finds by any search term, accents off", () => {
    expect(
      filterCatalog(rows, {
        q: "hing",
        category: "",
        allergen: "",
        nutrition: "",
        photo: "",
      }).map((r) => r.id),
    ).toEqual(["asafoetida"]);
    expect(
      filterCatalog(rows, {
        q: "panir",
        category: "",
        allergen: "",
        nutrition: "",
        photo: "",
      }).map((r) => r.id),
    ).toEqual(["paneer"]);
  });

  it("filters for the clean-up work", () => {
    const none = { q: "", category: "", allergen: "", nutrition: "", photo: "" };
    expect(filterCatalog(rows, { ...none, nutrition: "none" }).map((r) => r.id)).toEqual([
      "salt",
    ]);
    expect(filterCatalog(rows, { ...none, photo: "missing" })).toHaveLength(2);
    expect(filterCatalog(rows, { ...none, allergen: "none" })).toHaveLength(2);
    expect(filterCatalog(rows, { ...none, allergen: "dairy" }).map((r) => r.id)).toEqual([
      "paneer",
    ]);
  });
});

describe("the editor", () => {
  it("lists what a draft changes, in words", () => {
    const draft = withNutrients(structuredClone(paneer), (n) => ({ ...n, kcal: 321 }));
    draft.ingredient.jain = false;
    draft.ingredient.search_terms = ["panir", "chhena"];
    expect(documentChanges(paneer, draft)).toEqual([
      { label: "Search terms", was: "panir", now: "panir, chhena" },
      { label: "Jain", was: "yes", now: "no" },
      { label: "Energy", was: "299", now: "321" },
    ]);
  });

  it("adds an own nutrient record when there is none", () => {
    const bare = { ...paneer, nutrients: [{ id: "paneer-tikka", variant_of: "paneer" }] };
    const next = withNutrients(bare, (n) => ({ ...n, state: "raw" }));
    expect(next.nutrients?.[0]).toEqual({ id: "paneer", state: "raw" });
    expect(next.nutrients).toHaveLength(2);
  });

  it("sums up the per-serving moves and badges", () => {
    const list = [
      affected("a", {
        nutrition: { kcal: [300, 306] },
        notes: ["gains the high-protein badge"],
      }),
      affected("b", { nutrition: { kcal: [200, 222], protein_g: [10, 14.1] } }),
    ];
    expect(rangeText(range(list, "kcal"), "kcal")).toBe("+6 to +22 kcal");
    expect(rangeText(range(list, "protein_g"), "g", 1)).toBe("+4.1 g");
    expect(rangeText(range([], "kcal"), "kcal")).toBe("No change");
    expect(badgeMoves(list)).toEqual({ gains: [["High protein", 1]], losses: [] });
  });
});

describe("the changeset", () => {
  it("groups looser lines by ingredient and answer", () => {
    const groups = looserGroups([
      affected("r1", { looser: ["now vegan"] }),
      affected("r2", { looser: ["now vegan"] }),
      affected("r3", { ingredients: ["paneer"], looser: ["now vegan"] }),
    ]);
    expect(groups.map((g) => [g.ingredients, g.lines])).toEqual([
      [["ghee"], ["r1:now vegan", "r2:now vegan"]],
      [["paneer"], ["r3:now vegan"]],
    ]);
  });
});
