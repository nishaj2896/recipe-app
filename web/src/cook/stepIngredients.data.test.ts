/// <reference types="node" />
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { parse } from "smol-toml";

import type { RecipeIngredient } from "../api/client";
import { namedInNoStep } from "./stepIngredients";

// The repository's data files: vitest runs from web/.
const DATA = join(process.cwd(), "..", "data");

interface CatalogFile {
  ingredient: { id: string; name: string; search_terms?: string[] }[];
}
interface RecipeFile {
  recipe: { name: string; steps: string[]; ingredients: { id: string }[] }[];
}

const read = (...path: string[]) => readFileSync(join(DATA, ...path), "utf8");

/**
 * ADR-0016 rule 3: the ingredients that no step names, across every recipe
 * in data/recipes. They still show on the Get ready card, so the list is
 * information for future content fixes, not a failure.
 */
test("ingredients named in no step are listed", () => {
  const catalog = (parse(read("ingredients.v1.toml")) as unknown as CatalogFile)
    .ingredient;
  const names = new Map(catalog.map((item) => [item.id, item.name]));
  const terms = catalog.map((item) => ({
    id: item.id,
    search_terms: item.search_terms ?? [],
  }));

  const unnamed: string[] = [];
  let recipes = 0;
  const files = readdirSync(join(DATA, "recipes")).filter((file) =>
    file.endsWith(".toml"),
  );
  for (const file of files) {
    const { recipe } = parse(read("recipes", file)) as unknown as RecipeFile;
    for (const { name, steps, ingredients } of recipe) {
      recipes += 1;
      const items: RecipeIngredient[] = ingredients.map(({ id }) => ({
        id,
        name: names.get(id) ?? id,
        amount: null,
        unit: null,
      }));
      for (const item of namedInNoStep(steps, items, terms)) {
        unnamed.push(`${name}: ${item.name}`);
      }
    }
  }

  expect(recipes).toBeGreaterThanOrEqual(1000);
  if (unnamed.length > 0) {
    console.info(
      `${String(unnamed.length)} ingredients are named in no step:\n${unnamed.join("\n")}`,
    );
  }
});
