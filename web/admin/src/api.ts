import type { Comparison, Me, Recipe, RecipePage, Totals } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

// Same origin: Cloudflare Access adds the sign-in to every request itself.
async function get<T>(
  path: string,
  params: Record<string, string | number> = {},
): Promise<T> {
  const query = new URLSearchParams(
    Object.entries(params).map(([key, value]) => [key, String(value)]),
  ).toString();
  const response = await fetch(query ? `${path}?${query}` : path, {
    credentials: "same-origin",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new ApiError(response.status, `${path} answered ${response.status}`);
  }
  return (await response.json()) as T;
}

export const api = {
  me: () => get<Me>("/api/me"),
  totals: () => get<Totals>("/api/totals"),
  recipes: (q: string, cuisine: string, offset: number) =>
    get<RecipePage>("/api/recipes", {
      q,
      offset,
      limit: 50,
      ...(cuisine ? { cuisine } : {}),
    }),
  recipe: (id: string, version?: number) =>
    get<Recipe>(`/api/recipes/${encodeURIComponent(id)}`, version ? { version } : {}),
  compare: (id: string, from: number, to: number) =>
    get<Comparison>(`/api/recipes/${encodeURIComponent(id)}/compare`, { from, to }),
};
