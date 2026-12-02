// The servings last chosen in Cook Mode, for the recipe screen it returns to
// (ADR-0016 rule 1). Cook Mode is left with the browser's Back, which can't
// change the URL it returns to, so the number is handed over here instead.

let handed: { recipeId: string; servings: number } | null = null;

export function handOffServings(recipeId: string, servings: number): void {
  handed = { recipeId, servings };
}

/** The servings handed over for this recipe, if any. Doesn't clear them. */
export function peekServings(recipeId: string): number | null {
  return handed?.recipeId === recipeId ? handed.servings : null;
}

export function clearServings(recipeId: string): void {
  if (handed?.recipeId === recipeId) handed = null;
}
