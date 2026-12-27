import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";

import { Compare } from "./Compare";
import { Layout } from "./Layout";
import { RecipeDetail } from "./RecipeDetail";
import { RecipeList } from "./RecipeList";
import type { Answers, Recipe, Version } from "./types";

const ID = "01a188ea-3cb4-4c1e-9a52-0d6c4a1f0b11";

const answers: Answers = {
  diet: "vegan",
  allergens: [],
  gluten_free: true,
  jain: false,
  halal: true,
  onion_garlic: false,
  badges: [],
  iron_rich: false,
  photo: null,
};

const version = (n: number, status: string): Version => ({
  version: n,
  status,
  sha256: "8f21c4".padEnd(64, "0"),
  based_on: n > 1 ? n - 1 : null,
  author: "git import",
  created_at: "2026-12-09T07:00:00Z",
  publisher: "git import",
  published_at: "2026-12-09T07:00:00Z",
});

function recipe(n: number, step: string, coconut: number): Recipe {
  return {
    id: ID,
    file: "south-indian.toml",
    position: 41,
    status: "live",
    published_version: 2,
    version: n,
    document: {
      id: ID,
      name: "Carrot Poriyal",
      serves: 4,
      cuisine: "south-indian",
      ingredients: [
        { id: "carrot", amount: 4, unit: "medium" },
        { id: "coconut", amount: coconut, unit: "cup" },
      ],
      steps: [step, "Serve."],
    },
    ingredient_names: { carrot: "Carrot", coconut: "Coconut" },
    pair_names: {},
    answers,
    answers_problem: null,
    versions: [version(2, "published"), version(1, "superseded")],
  };
}

function serve(routes: Record<string, unknown>) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      const path = url.split("?")[0] ?? url;
      const key = url.includes("version=1") ? `${path}@1` : path;
      if (!(key in routes)) return Promise.resolve(new Response("", { status: 404 }));
      const body = routes[key];
      if (typeof body === "number")
        return Promise.resolve(new Response("", { status: body }));
      return Promise.resolve(Response.json(body));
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
            <Route index element={<RecipeList />} />
            <Route path="recipes/:id" element={<RecipeDetail />} />
            <Route path="recipes/:id/compare" element={<Compare />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const me = { email: "owner@example.com", role: "owner", can_edit: false };
const totals = {
  recipes: 1952,
  drafts: 0,
  ingredients: 845,
  last_publish: "2026-12-09T13:52:00Z",
  last_actor: "git import",
  read_only: true,
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("admin screens", () => {
  it("lists recipes with their version and status", async () => {
    serve({
      "/api/me": me,
      "/api/totals": totals,
      "/api/recipes": {
        total: 1,
        recipes: [
          {
            id: ID,
            name: "Carrot Poriyal",
            cuisine: "south-indian",
            courses: ["sides"],
            pairs_with: ["Sambar", "Rasam"],
            version: 2,
            status: "published",
            published_at: "2026-12-09T07:00:00Z",
            publisher: "git import",
            photo: null,
          },
        ],
      },
    });
    show("/");
    const link = await screen.findByRole("link", { name: /Carrot Poriyal/ });
    expect(link).toHaveAttribute("href", `/recipes/${ID}`);
    expect(screen.getByText("Pairs with Sambar, Rasam")).toBeInTheDocument();
    expect(screen.getByText("South Indian", { selector: "td" })).toBeInTheDocument();
    expect(await screen.findByText(/1–1 of 1 recipes/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /New draft/ })).toBeDisabled();
    expect(screen.getByText("owner@example.com")).toBeInTheDocument();
  });

  it("searches after typing stops", async () => {
    serve({
      "/api/me": me,
      "/api/totals": totals,
      "/api/recipes": { total: 0, recipes: [] },
    });
    show("/");
    await userEvent.type(
      screen.getByRole("searchbox", { name: "Search recipes" }),
      "zzz",
    );
    expect(await screen.findByText("No recipe matches “zzz”.")).toBeInTheDocument();
    // The empty first page can answer before the search's pause ends, so
    // wait for the searched request rather than read the calls at once.
    await waitFor(() => {
      const calls = vi.mocked(fetch).mock.calls.map(([url]) => url as string);
      expect(calls.filter((url) => url.startsWith("/api/recipes?")).at(-1)).toContain(
        "q=zzz",
      );
    });
  });

  it("shows a recipe, its food rules and its history", async () => {
    serve({
      "/api/me": me,
      "/api/totals": totals,
      [`/api/recipes/${ID}`]: recipe(2, "Peel and coarsely grate the carrots.", 0.25),
    });
    show(`/recipes/${ID}`);
    expect(
      await screen.findByRole("heading", { name: "Carrot Poriyal" }),
    ).toBeInTheDocument();
    expect(screen.getByText("¼ cup")).toBeInTheDocument();
    expect(screen.getByText("Peel and coarsely grate the carrots.")).toBeInTheDocument();
    const rules = screen.getByText("Diet").closest("dl");
    expect(rules).not.toBeNull();
    expect(within(rules as HTMLElement).getByText("Vegan")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Compare with v1" })).toHaveAttribute(
      "href",
      `/recipes/${ID}/compare?from=1&to=2`,
    );
    expect(screen.getByRole("button", { name: "Edit as draft" })).toBeDisabled();
  });

  it("compares two versions word by word", async () => {
    serve({
      "/api/me": me,
      "/api/totals": totals,
      [`/api/recipes/${ID}/compare`]: {
        id: ID,
        old_version: 1,
        new_version: 2,
        changes: [
          {
            field: "ingredients[1]",
            old: { id: "coconut", amount: 0.333, unit: "cup" },
            new: { id: "coconut", amount: 0.25, unit: "cup" },
          },
          {
            field: "steps[0]",
            old: "Peel and finely chop the carrots.",
            new: "Peel and coarsely grate the carrots.",
          },
        ],
        old_answers: answers,
        new_answers: { ...answers, allergens: ["dairy"], diet: "vegetarian" },
        safety: {
          looser: [],
          stricter: ["now vegetarian (was vegan)", "now lists dairy"],
          notes: [],
        },
      },
      [`/api/recipes/${ID}@1`]: recipe(1, "Peel and finely chop the carrots.", 0.333),
      [`/api/recipes/${ID}`]: recipe(2, "Peel and coarsely grate the carrots.", 0.25),
    });
    show(`/recipes/${ID}/compare?from=1&to=2`);
    expect(
      await screen.findByRole("heading", { name: "Carrot Poriyal: v1 → v2" }),
    ).toBeInTheDocument();
    expect(screen.getByText("finely chop", { selector: "del" })).toBeInTheDocument();
    expect(screen.getByText("coarsely grate", { selector: "ins" })).toBeInTheDocument();
    expect(screen.getByText("Ingredient · Coconut")).toBeInTheDocument();
    expect(screen.getByText("Step 1")).toBeInTheDocument();
    expect(screen.getByText("now lists dairy")).toBeInTheDocument();
    expect(screen.getByText("Vegan → Vegetarian")).toBeInTheDocument();
    expect(
      screen.getByText("1 of 2 ingredients unchanged · 1 of 2 steps unchanged"),
    ).toBeInTheDocument();
  });

  it("tells a signed-in person without a role that they are not allowed", async () => {
    serve({ "/api/me": 403, "/api/totals": 403 });
    show("/");
    expect(
      await screen.findByRole("heading", { name: "Not allowed" }),
    ).toBeInTheDocument();
  });
});
