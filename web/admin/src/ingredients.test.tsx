import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";

import { ChangesetDetail } from "./ChangesetDetail";
import { IngredientEditor } from "./IngredientEditor";
import { IngredientList } from "./IngredientList";
import { Layout } from "./Layout";
import type {
  CatalogList,
  CatalogRow,
  ChangesetDetail as Detail,
  IngredientDocument,
  IngredientDraft,
  IngredientImpact,
} from "./types";

type Handler = { answer: (body: unknown) => unknown } | object | number | null;

function serve(routes: Record<string, Handler>) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const path = url.split("?")[0] ?? url;
      const key = `${init?.method ?? "GET"} ${path}`;
      if (!(key in routes)) return Promise.resolve(new Response("", { status: 404 }));
      const handler = routes[key];
      const body: unknown =
        typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      const answer =
        handler && typeof handler === "object" && "answer" in handler
          ? handler.answer(body)
          : handler;
      if (answer === 204) return Promise.resolve(new Response(null, { status: 204 }));
      return Promise.resolve(Response.json(answer));
    }),
  );
}

function show(at: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[at]}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="ingredients" element={<IngredientList />} />
            <Route path="ingredients/:id" element={<IngredientEditor />} />
            <Route path="changesets/:id" element={<ChangesetDetail />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const row = (id: string, name: string, extra: Partial<CatalogRow> = {}): CatalogRow => ({
  id,
  name,
  search_terms: [],
  category: { id: "dairy-and-eggs", name: "Dairy & eggs" },
  ingredient_class: "A",
  kind: null,
  diet: "vegetarian",
  jain: true,
  allergens: ["dairy"],
  nutrition: "usda",
  photo: null,
  used_in: 72,
  retired: false,
  published_version: 1,
  draft_version: null,
  draft_status: null,
  ...extra,
});

const catalog: CatalogList = {
  categories: [
    { id: "dairy-and-eggs", name: "Dairy & eggs" },
    { id: "spices", name: "Spices & seasonings" },
  ],
  ingredients: [
    row("paneer", "Paneer", {
      search_terms: ["panir"],
      draft_version: 2,
      draft_status: "draft",
    }),
    row("asafoetida", "Asafoetida", {
      search_terms: ["hing"],
      category: { id: "spices", name: "Spices & seasonings" },
      ingredient_class: "S",
      diet: "vegan",
      allergens: [],
      nutrition: "none",
      used_in: 211,
    }),
  ],
};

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
  nutrients: [{ id: "paneer", fdc_id: 172223, fdc_name: "Queso fresco", kcal: 299 }],
  weights: [{ id: "paneer", unit: "cup", grams: 150 }],
};

const draft: IngredientDraft = {
  ingredient_id: "paneer",
  version: 2,
  based_on: 1,
  status: "draft",
  author: "writer@example.com",
  created_at: "2027-01-02T17:00:00Z",
  document: paneer,
  changeset_id: null,
  published_version: 1,
};

const impact = (terms: string[]): IngredientImpact => ({
  id: "paneer",
  version: 0,
  name: "Paneer",
  retired: false,
  problems: [],
  clashes: terms.includes("hing") ? ["“hing” is already a name of Asafoetida"] : [],
  recipes: 72,
  catalog_problems: [],
  affected: [
    {
      id: "r1",
      name: "Palak Paneer",
      looser: [],
      stricter: [],
      notes: ["gains the high-protein badge"],
      nutrition: { kcal: [300, 306], protein_g: [18, 19.5] },
    },
  ],
});

const base = {
  "GET /api/me": { email: "writer@example.com", role: "writer", can_edit: true },
  "GET /api/totals": {
    recipes: 1952,
    drafts: 0,
    ingredients: 845,
    last_publish: null,
    last_actor: null,
    read_only: false,
  },
  "GET /api/changesets": [],
  "GET /api/catalog": catalog,
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ingredient screens", () => {
  it("lists the catalog and filters it in the page", async () => {
    serve(base);
    show("/ingredients");
    expect(await screen.findByRole("link", { name: "Paneer" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ingredients\s*2/ })).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("None yet")).toBeInTheDocument();
    expect(within(table).getByText("Staple")).toBeInTheDocument();

    await userEvent.type(screen.getByRole("searchbox"), "hing");
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: "Paneer" })).not.toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: "Asafoetida" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New ingredient" })).toBeDisabled();
  });

  it("edits a draft, shows what it changes and saves", async () => {
    const saved: unknown[] = [];
    serve({
      ...base,
      "GET /api/catalog/paneer": {
        row: catalog.ingredients[0],
        document: paneer,
        categories: catalog.categories,
        recipe_names: ["Palak Paneer", "Kadai Paneer"],
      },
      "GET /api/ingredients/paneer/draft": draft,
      "POST /api/ingredients/preview": {
        answer: (body) =>
          impact(
            (body as { document: IngredientDocument }).document.ingredient.search_terms ??
              [],
          ),
      },
      "PUT /api/ingredients/paneer/draft/2": {
        answer: (body) => {
          saved.push(body);
          return { sha256: "0".repeat(64) };
        },
      },
    });
    show("/ingredients/paneer");
    expect(await screen.findByRole("heading", { name: "Paneer" })).toBeInTheDocument();
    const panel = screen.getByRole("region", { name: "What this changes" });
    expect(await within(panel).findByText("+6 kcal")).toBeInTheDocument();
    expect(within(panel).getByText("Gain “High protein”")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("New search term"), "hing{Enter}");
    expect(
      await screen.findByText("“hing” is already a name of Asafoetida"),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove hing" }));

    await userEvent.type(screen.getByLabelText("New search term"), "chhena{Enter}");
    expect(
      await within(panel).findByText("“chhena” now finds paneer"),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Not Jain" }));
    const energy = screen.getByLabelText(/^Energy/);
    await userEvent.clear(energy);
    await userEvent.type(energy, "321.5");
    expect(screen.getByText("was 299")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Compare with v1" }));
    const changes = screen.getByRole("region", { name: "Changes since v1" });
    expect(within(changes).getByText("Jain")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => {
      expect(saved).toHaveLength(1);
    });
    const document = (saved[0] as { document: IngredientDocument }).document;
    expect(document.ingredient.jain).toBe(false);
    expect(document.ingredient.search_terms).toEqual(["panir", "chhena"]);
    expect(document.nutrients?.[0]?.kcal).toBe(321.5);
  });

  it("groups an ingredient change's looser lines under one tick", async () => {
    const ticked: string[] = [];
    const detail: Detail = {
      id: "cs1",
      title: "Ghee is vegan?",
      status: "submitted",
      author: "writer@example.com",
      created_at: "2027-01-02T16:40:00Z",
      updated_at: "2027-01-02T16:55:00Z",
      submitted_at: "2027-01-02T16:55:00Z",
      checked_at: "2027-01-02T16:55:00Z",
      recipe_count: 0,
      ingredient_count: 1,
      passed: true,
      looser: 2,
      stricter: 0,
      report: {
        report_version: 1,
        passed: true,
        book_problems: [],
        recipes: [],
        looser_lines: ["r1:now vegan", "r2:now vegan"],
        catalog_problems: [],
        ingredients: [
          {
            id: "ghee",
            version: 2,
            name: "Ghee",
            retired: false,
            problems: [],
            clashes: [],
            recipes: 2,
          },
        ],
        affected: ["r1", "r2"].map((id) => ({
          id,
          name: id === "r1" ? "Dal Tadka" : "Jeera Rice",
          ingredients: ["ghee"],
          looser: ["now vegan"],
          stricter: [],
          notes: [],
          nutrition: {},
        })),
      },
      report_current: true,
      drafts: [],
      ticks: [],
      requests: [],
      publishing_on: true,
      ingredients: [
        {
          ...draft,
          ingredient_id: "ghee",
          status: "in_review",
          changeset_id: "cs1",
          document: {
            ingredient: { ...paneer.ingredient, id: "ghee", name: "Ghee" },
          },
        },
      ],
      ingredient_publishing_on: false,
    };
    serve({
      ...base,
      "GET /api/me": { email: "reviewer@example.com", role: "reviewer", can_edit: true },
      "GET /api/changesets/cs1": detail,
      "POST /api/changesets/cs1/ticks": {
        answer: (body) => {
          const line = (body as { line: string }).line;
          ticked.push(line);
          return {
            ...detail,
            ticks: ticked.map((l) => ({
              line: l,
              actor: "reviewer@example.com",
              at: "2027-01-02T17:00:00Z",
              reason: "",
            })),
          };
        },
      },
    });
    show("/changesets/cs1");
    const safety = await screen.findByRole("region", {
      name: "Food safety of recipes that use these ingredients",
    });
    expect(within(safety).getByText("2 recipes")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Recipes" })).not.toBeInTheDocument();
    expect(
      screen.getAllByText(/Ingredient publishing turns on at the catalog switch-over/)
        .length,
    ).toBeGreaterThan(0);

    await userEvent.click(
      within(safety).getByRole("checkbox", { name: /Confirm for 2 recipes/ }),
    );
    await waitFor(() => {
      expect(ticked).toEqual(["r1:now vegan", "r2:now vegan"]);
    });
    expect(await within(safety).findByText("Confirmed")).toBeInTheDocument();
  });
});
