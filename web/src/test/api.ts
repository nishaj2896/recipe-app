import { vi } from "vitest";

import type { CatalogIngredient, RecipeCard, StapleKindGroup } from "../api/client";
import type { components } from "../api/schema";

function ingredient(
  id: string,
  name: string,
  category: [string, string],
  searchTerms: string[] = [],
): CatalogIngredient {
  return {
    id,
    name,
    class: "A",
    kind: null,
    category: { id: category[0], name: category[1] },
    diet: "vegan",
    search_terms: searchTerms,
  };
}

const VEG: [string, string] = ["vegetables", "Vegetables"];
const DAIRY: [string, string] = ["dairy-and-eggs", "Dairy & eggs"];

/** A small catalog in the API's own shape and order. */
export const CATALOG: CatalogIngredient[] = [
  ingredient("brinjal", "Brinjal", VEG, ["aubergine", "eggplant"]),
  ingredient("carrot", "Carrot", VEG),
  ingredient("potato", "Potato", VEG),
  ingredient("sweet-potato", "Sweet potato", VEG),
  ingredient("milk", "Milk", DAIRY),
  ingredient("paneer", "Paneer", DAIRY, ["cottage cheese"]),
  ingredient("egg", "Egg", DAIRY),
  { ...ingredient("salt", "Salt", ["spices-and-seasonings", "Spices"]), class: "S" },
];

export const STAPLES: StapleKindGroup[] = [
  {
    kind: "fresh",
    categories: [
      {
        id: "vegetables",
        name: "Vegetables",
        staples: [
          { id: "onion", name: "Onion" },
          { id: "tomato", name: "Tomato" },
        ],
      },
    ],
  },
  {
    kind: "pantry",
    categories: [
      {
        id: "spices-and-seasonings",
        name: "Spices",
        staples: [
          { id: "salt", name: "Salt" },
          { id: "turmeric", name: "Turmeric" },
        ],
      },
    ],
  },
];

type SearchRequest = components["schemas"]["SearchRequest"];
type SearchResponse = components["schemas"]["SearchResponse"];

const ref = (id: string) => ({ id, name: id.charAt(0).toUpperCase() + id.slice(1) });

/** A scored card; ids are UUIDs, as the API's are. */
export function recipe(
  n: number,
  name: string,
  matched: string[],
  missing: string[] = [],
): RecipeCard {
  return {
    id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
    name,
    gluten_free_oats: false,
    tier: "scored",
    match_percentage: Math.round(
      (100 * matched.length) / (matched.length + missing.length),
    ),
    matched_ingredients: matched.map(ref),
    missing_ingredients: missing.map(ref),
    assumed_staples: [ref("salt")],
    prep_minutes: 10,
    cook_minutes: 20,
    total_minutes: 30,
    diet: "vegetarian",
    plan_ahead: null,
    image: null,
    cuisine: "north-indian",
    courses: ["mains"],
    moods: ["comforting"],
    weather_fit: false,
    in_mood: false,
    jain: false,
    allergens: [],
    nutrition: null,
  };
}

export const DECK = [
  recipe(1, "Matar Paneer", ["paneer", "potato"], ["cream"]),
  recipe(2, "Aloo Gobi", ["potato"], ["cauliflower", "cream"]),
  recipe(3, "Egg Bhurji", ["egg", "milk"]),
];

/** The full recipe behind a card, as GET /recipes/{id} returns it. */
export function detailOf(card: RecipeCard): RecipeDetail {
  return {
    id: card.id,
    name: card.name,
    gluten_free_oats: false,
    prep_minutes: card.prep_minutes,
    cook_minutes: card.cook_minutes,
    total_minutes: card.total_minutes,
    diet: card.diet,
    plan_ahead: card.plan_ahead,
    serves: 4,
    ingredients: [
      ...card.matched_ingredients,
      ...card.missing_ingredients,
      ...card.assumed_staples,
    ].map((item) => ({ ...item, amount: 1, unit: "cup" as const })),
    steps: ["Gather everything.", "Cook it all together."],
    image: null,
    cuisine: card.cuisine,
    courses: card.courses,
    moods: card.moods,
    jain: card.jain,
    allergens: [],
    pairs_with: [],
    nutrition: null,
  };
}

/** A recipe as GET /recipes/cards returns it (ADR-0019). */
export function summaryOf(detail: RecipeDetail): components["schemas"]["PairCard"] {
  return {
    id: detail.id,
    name: detail.name,
    total_minutes: detail.total_minutes,
    courses: detail.courses,
    diet: detail.diet,
    jain: detail.jain,
    allergens: detail.allergens.map((source) => source.allergen),
    ingredient_ids: detail.ingredients.map((item) => item.id),
    gluten_free_oats: detail.gluten_free_oats,
    image: detail.image,
    plan_ahead: detail.plan_ahead,
  };
}

/** A deck card as the recipe search returns it. */
export function foundOf(card: RecipeCard): components["schemas"]["FoundRecipe"] {
  return {
    id: card.id,
    name: card.name,
    gluten_free_oats: false,
    cuisine: card.cuisine,
    total_minutes: card.total_minutes,
    diet: card.diet,
    jain: card.jain,
    image: card.image,
    allergens: card.allergens,
    ingredient_ids: [
      ...card.matched_ingredients,
      ...card.missing_ingredients,
      ...card.assumed_staples,
    ].map((item) => item.id),
    nutrition: card.nutrition,
    fits: true,
  };
}

export type SearchHandler = (body: SearchRequest) => SearchResponse | Response;

/** One deck: every card, no next page, nothing ignored. */
export const oneDeck: SearchHandler = (body) => ({
  results: DECK.filter((card) => !body.hidden_recipe_ids.includes(card.id)),
  next_cursor: null,
  ignored_ingredients: [],
});

type RecipeDetail = components["schemas"]["RecipeDetail"];

/**
 * Answers the API's catalog routes from the fixtures above, searches with
 * `search`, and answers a deck card's recipe with `detail`. Every search
 * body is kept in `searches`.
 */
export function stubApi(
  search: SearchHandler = oneDeck,
  detail: (card: RecipeCard) => RecipeDetail = detailOf,
): { searches: SearchRequest[] } {
  const searches: SearchRequest[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const path = new URL(request.url).pathname;
      const recipeId = /^\/api\/v1\/recipes\/([0-9a-f-]{36})$/.exec(path)?.[1];
      if (recipeId) {
        const card = DECK.find((item) => item.id === recipeId);
        return card
          ? Response.json(detail(card))
          : Response.json(
              { type: "/problems/not-found", title: "Not Found", status: 404 },
              { status: 404, headers: { "content-type": "application/problem+json" } },
            );
      }
      if (path === "/api/v1/recipes/cards") {
        const ids = new URL(request.url).searchParams.getAll("ids");
        const results = ids.flatMap((id) => {
          const card = DECK.find((item) => item.id === id);
          return card ? [summaryOf(detail(card))] : [];
        });
        return Response.json({ results });
      }
      if (path === "/api/v1/recipes") {
        const params = new URL(request.url).searchParams;
        const q = (params.get("q") ?? "").toLowerCase();
        const limit = Number(params.get("limit") ?? "8");
        const offset = Number(params.get("offset") ?? "0");
        const all = DECK.filter((card) => card.name.toLowerCase().includes(q));
        return Response.json({
          results: all.slice(offset, offset + limit).map(foundOf),
          total: all.length,
          fit_total: all.length,
        });
      }
      if (path === "/api/v1/recipes/search") {
        const body = (await request.json()) as SearchRequest;
        searches.push(body);
        const answer = search(body);
        return answer instanceof Response ? answer : Response.json(answer);
      }
      const body =
        path === "/api/v1/ingredients"
          ? { ingredients: CATALOG }
          : path === "/api/v1/staples"
            ? { groups: STAPLES }
            : null;
      return body
        ? Response.json(body)
        : new Response(null, { status: 404, statusText: "Not Found" });
    }),
  );
  return { searches };
}
