import type { CatalogIngredient, RecipeIngredient } from "../api/client";
import { findSpoken } from "../pantry/spoken";

/**
 * For each step, the recipe's ingredients it names, in the order named
 * (ADR-0016 rule 3). Steps never state amounts, so this is how a step card
 * shows them. It uses the voice input's matcher: longest phrase first, rough
 * singulars, and the catalog's other names, so "sweet potatoes" is Sweet
 * potato and "aubergine" is Brinjal. Only this recipe's ingredients count.
 */
export function stepIngredients(
  steps: readonly string[],
  ingredients: readonly RecipeIngredient[],
  catalog: readonly Pick<CatalogIngredient, "id" | "search_terms">[] = [],
): RecipeIngredient[][] {
  const otherNames = new Map(catalog.map((item) => [item.id, item.search_terms]));
  return steps.map((step) =>
    findSpoken(ingredients, step, (item) => otherNames.get(item.id) ?? []),
  );
}

/** The ingredients no step names: the Get ready card still lists them. */
export function namedInNoStep(
  steps: readonly string[],
  ingredients: readonly RecipeIngredient[],
  catalog: readonly Pick<CatalogIngredient, "id" | "search_terms">[] = [],
): RecipeIngredient[] {
  const named = new Set(stepIngredients(steps, ingredients, catalog).flat());
  return ingredients.filter((item) => !named.has(item));
}
