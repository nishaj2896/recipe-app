import type {
  Catalog,
  CatalogEntry,
  CatalogList,
  IngredientDocument,
  IngredientDraft,
  IngredientImpact,
  CarryPlaces,
  ChangesetDetail,
  ChangesetSummary,
  Comparison,
  Draft,
  Me,
  Preview,
  PublishLogEntry,
  AuditEntry,
  AuditFilters,
  Recipe,
  RecipeDocument,
  RecipePage,
  Totals,
} from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

// The audit log's filters as query parameters; empty ones are left out.
export function auditParams(filters: AuditFilters): Record<string, string> {
  const out: Record<string, string> = {};
  if (filters.person) out.person = filters.person;
  if (filters.action) out.action = filters.action;
  if (filters.days) out.days = filters.days;
  if (filters.q.trim()) out.q = filters.q.trim();
  return out;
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

// Writes: always a JSON body (the server refuses anything else) from this
// origin, which the browser names in the Origin header; the server and the
// Worker both check it (cross-site request forgery).
async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers:
      method === "DELETE"
        ? { Accept: "application/json" }
        : { Accept: "application/json", "Content-Type": "application/json" },
    body: method === "DELETE" ? null : JSON.stringify(body ?? {}),
  });
  if (!response.ok) {
    throw new ApiError(response.status, await reason(response));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

// The server's own words when it refuses (FastAPI's `detail`).
async function reason(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // not JSON: fall through
  }
  return `The server answered ${response.status}.`;
}

const recipePath = (id: string) => `/api/recipes/${encodeURIComponent(id)}`;
const changesetPath = (id: string) => `/api/changesets/${encodeURIComponent(id)}`;
const ingredientPath = (id: string) => `/api/ingredients/${encodeURIComponent(id)}`;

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
  ingredients: () => get<Catalog>("/api/ingredients"),

  draft: (id: string) => get<Draft | null>(`${recipePath(id)}/draft`),
  startDraft: (id: string) =>
    send<{ version: number }>("POST", `${recipePath(id)}/draft`),
  saveDraft: (id: string, version: number, document: RecipeDocument) =>
    send<{ sha256: string }>("PUT", `${recipePath(id)}/draft/${version}`, { document }),
  discardDraft: (id: string, version: number) =>
    send<undefined>("DELETE", `${recipePath(id)}/draft/${version}`),
  previewCarry: (id: string, version: number) =>
    get<CarryPlaces>(`${recipePath(id)}/draft/${version}/carry`),
  carryDraft: (id: string, version: number) =>
    send<CarryPlaces & { version: number }>(
      "POST",
      `${recipePath(id)}/draft/${version}/carry`,
    ),
  checkCarry: (id: string, version: number) =>
    send<undefined>("POST", `${recipePath(id)}/draft/${version}/carry/checked`),
  preview: (id: string, document: RecipeDocument) =>
    send<Preview>("POST", "/api/preview", { recipe_id: id, document }),

  catalog: () => get<CatalogList>("/api/catalog"),
  catalogEntry: (id: string) =>
    get<CatalogEntry>(`/api/catalog/${encodeURIComponent(id)}`),
  ingredientDraft: (id: string) =>
    get<IngredientDraft | null>(`${ingredientPath(id)}/draft`),
  startIngredientDraft: (id: string) =>
    send<{ version: number }>("POST", `${ingredientPath(id)}/draft`),
  saveIngredientDraft: (id: string, version: number, document: IngredientDocument) =>
    send<{ sha256: string }>("PUT", `${ingredientPath(id)}/draft/${version}`, {
      document,
    }),
  discardIngredientDraft: (id: string, version: number) =>
    send<undefined>("DELETE", `${ingredientPath(id)}/draft/${version}`),
  previewIngredient: (id: string, document: IngredientDocument) =>
    send<IngredientImpact>("POST", "/api/ingredients/preview", {
      ingredient_id: id,
      document,
    }),
  addIngredient: (id: string, ingredient: string) =>
    send<undefined>("POST", `${changesetPath(id)}/ingredients`, {
      ingredient_id: ingredient,
    }),
  removeIngredient: (id: string, ingredient: string) =>
    send<undefined>(
      "DELETE",
      `${changesetPath(id)}/ingredients/${encodeURIComponent(ingredient)}`,
    ),

  changesets: (status: string) => get<ChangesetSummary[]>("/api/changesets", { status }),
  changeset: (id: string) => get<ChangesetDetail>(changesetPath(id)),
  openChangeset: (title: string) =>
    send<{ id: string }>("POST", "/api/changesets", { title }),
  rename: (id: string, title: string) =>
    send<undefined>("PATCH", changesetPath(id), { title }),
  addRecipe: (id: string, recipe: string) =>
    send<undefined>("POST", `${changesetPath(id)}/recipes`, { recipe_id: recipe }),
  removeRecipe: (id: string, recipe: string) =>
    send<undefined>(
      "DELETE",
      `${changesetPath(id)}/recipes/${encodeURIComponent(recipe)}`,
    ),
  check: (id: string) => send<ChangesetDetail>("POST", `${changesetPath(id)}/check`),
  submit: (id: string) => send<ChangesetDetail>("POST", `${changesetPath(id)}/submit`),
  withdraw: (id: string) => send<undefined>("POST", `${changesetPath(id)}/withdraw`),
  tick: (id: string, line: string, reason: string) =>
    send<ChangesetDetail>("POST", `${changesetPath(id)}/ticks`, { line, reason }),
  tickGroup: (id: string, lines: string[], reason: string) =>
    send<ChangesetDetail>("POST", `${changesetPath(id)}/ticks`, { lines, reason }),
  publish: (id: string, reason: string) =>
    send<ChangesetDetail>("POST", `${changesetPath(id)}/publish`, { reason }),
  carryChangeset: (id: string) =>
    send<{ id: string }>("POST", `${changesetPath(id)}/carry`),
  auditLog: (filters: AuditFilters, before?: number) =>
    get<AuditEntry[]>("/api/audit-log", {
      ...auditParams(filters),
      ...(before ? { before } : {}),
    }),
  auditFilters: () =>
    get<{ people: string[]; actions: string[] }>("/api/audit-log/filters"),
  publishLog: (recipe: string, source: string, before?: number) =>
    get<PublishLogEntry[]>("/api/publish-log", {
      ...(recipe ? { recipe } : {}),
      ...(source ? { source } : {}),
      ...(before ? { before } : {}),
    }),
};
