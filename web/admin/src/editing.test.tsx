import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";

import { AuditLog } from "./AuditLog";
import { ChangesetDetail } from "./ChangesetDetail";
import { Changesets } from "./Changesets";
import { Editor } from "./Editor";
import { Layout } from "./Layout";
import { PublishLog } from "./PublishLog";
import type {
  Answers,
  ChangesetDetail as Detail,
  ChangesetSummary,
  Draft,
  Recipe,
  RecipeDocument,
} from "./types";

const ID = "01a188ea-3cb4-4c1e-9a52-0d6c4a1f0b11";
const SET = "0b6c7e1a-1111-4c1e-9a52-0d6c4a1f0b11";

const answers: Answers = {
  diet: "vegan",
  allergens: ["mustard"],
  gluten_free: true,
  jain: false,
  halal: true,
  onion_garlic: false,
  badges: [],
  iron_rich: false,
  photo: null,
};

const document: RecipeDocument = {
  id: ID,
  name: "Carrot Poriyal",
  serves: 4,
  prep_minutes: 10,
  cook_minutes: 10,
  cuisine: "south-indian",
  courses: ["sides"],
  moods: ["savoury"],
  ingredients: [
    { id: "carrot", amount: 4, unit: "medium" },
    { id: "green-chillies", amount: 2, unit: "piece" },
  ],
  steps: ["Grate the carrots.", "Cook for 5 minutes."],
};

const published: Recipe = {
  id: ID,
  file: "south-indian.toml",
  position: 41,
  status: "live",
  published_version: 2,
  version: 2,
  document,
  ingredient_names: { carrot: "Carrot", "green-chillies": "Green chillies" },
  pair_names: {},
  answers,
  answers_problem: null,
  versions: [],
};

const draft: Draft = {
  recipe_id: ID,
  version: 3,
  based_on: 2,
  status: "draft",
  author: "writer@example.com",
  created_at: "2026-12-09T16:52:00Z",
  document,
  changeset_id: null,
  published_version: 2,
  carried: null,
};

const totals = {
  recipes: 1952,
  drafts: 1,
  ingredients: 845,
  last_publish: "2026-12-09T13:52:00Z",
  last_actor: "git import",
  read_only: true,
};

const catalog = {
  units: ["tsp", "tbsp", "cup", "piece", "medium"],
  ingredients: [
    {
      id: "lemon-juice",
      name: "Lemon juice",
      diet: "vegan",
      allergens: [],
      jain: true,
      search_terms: [],
      units: ["tsp", "tbsp"],
    },
    {
      id: "lemon-curd",
      name: "Lemon curd",
      diet: "vegetarian",
      allergens: ["eggs", "dairy"],
      jain: false,
      search_terms: [],
      units: ["tbsp"],
    },
    {
      id: "carrot",
      name: "Carrot",
      diet: "vegan",
      allergens: [],
      jain: false,
      search_terms: [],
      units: ["medium"],
    },
  ],
};

const summary: ChangesetSummary = {
  id: SET,
  title: "Audit follow-ups, 9 Dec",
  status: "submitted",
  author: "writer@example.com",
  created_at: "2026-12-09T16:40:00Z",
  updated_at: "2026-12-09T16:55:00Z",
  submitted_at: "2026-12-09T16:55:00Z",
  checked_at: "2026-12-09T16:55:00Z",
  recipe_count: 1,
  ingredient_count: 0,
  passed: true,
  looser: 1,
  stricter: 1,
};

function detail(ticks: Detail["ticks"] = [], extra: Partial<Detail> = {}): Detail {
  return {
    ...summary,
    report: {
      report_version: 1,
      passed: true,
      book_problems: [],
      looser_lines: [`${ID}:no longer lists dairy`],
      recipes: [
        {
          id: ID,
          version: 3,
          name: "Carrot Poriyal",
          load_error: null,
          problems: [],
          looser: ["no longer lists dairy"],
          stricter: ["now lists tree-nuts"],
          notes: [],
        },
      ],
    },
    report_current: true,
    drafts: [{ ...draft, status: "in_review", changeset_id: SET }],
    ticks,
    requests: [],
    publishing_on: false,
    ingredients: [],
    ingredient_publishing_on: false,
    ...extra,
  };
}

const TICK = {
  line: `${ID}:no longer lists dairy`,
  actor: "reviewer@example.com",
  at: "2026-12-09T16:57:00Z",
  reason: "",
};

const REQUEST = {
  id: "5d2c0b1e-2222-4c1e-9a52-0d6c4a1f0b11",
  requested_by: "publisher@example.com",
  requested_at: "2026-12-09T17:04:00Z",
  reason: "",
  status: "pending" as const,
  started_at: null,
  finished_at: null,
  outcome: null,
  publish_counter: null,
};

// A fixed answer, or a function of the request's JSON body.
type Handler = { answer: (body: unknown) => unknown } | object | number;

// Answers by "METHOD path"; a function sees the request's JSON body.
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
            <Route path="recipes/:id/edit" element={<Editor />} />
            <Route path="changesets" element={<Changesets />} />
            <Route path="changesets/:id" element={<ChangesetDetail />} />
            <Route path="publish-log" element={<PublishLog />} />
            <Route path="audit-log" element={<AuditLog />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const base = (role: string, email: string) => ({
  "GET /api/me": { email, role, can_edit: true },
  "GET /api/totals": totals,
  "GET /api/changesets": [summary],
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("editing screens", () => {
  it("edits a draft: picks from the catalog, checks as you type, saves", async () => {
    const saved: unknown[] = [];
    serve({
      ...base("writer", "writer@example.com"),
      [`GET /api/recipes/${ID}`]: published,
      [`GET /api/recipes/${ID}/draft`]: draft,
      "GET /api/ingredients": catalog,
      "POST /api/preview": {
        answer: (body: unknown) => {
          const doc = (body as { document: RecipeDocument }).document;
          const unused = doc.ingredients?.some((i) => i.id === "lemon-juice");
          return {
            id: ID,
            version: 0,
            name: doc.name,
            load_error: null,
            problems: unused
              ? [
                  {
                    rule: "unused_ingredient",
                    message: "Lemon juice isn’t used in any step",
                  },
                ]
              : [],
            looser: [],
            stricter: [],
            notes: [],
            answers,
          };
        },
      },
      [`PUT /api/recipes/${ID}/draft/3`]: {
        answer: (body: unknown) => {
          saved.push(body);
          return { sha256: "ab" };
        },
      },
    });
    show(`/recipes/${ID}/edit`);

    expect(
      await screen.findByRole("heading", { name: "Carrot Poriyal" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Draft v3, based on published v2/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
    expect(await screen.findByText("Reads cleanly")).toBeInTheDocument();
    expect(
      screen.getByText("Same as published v2. Nothing would move."),
    ).toBeInTheDocument();

    const picker = screen.getByRole("combobox", { name: "Add an ingredient" });
    await userEvent.type(picker, "lem");
    const list = await screen.findByRole("listbox", { name: "Catalog ingredients" });
    const options = within(list).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual([
      expect.stringContaining("Lemon curd"),
      expect.stringContaining("Lemon juice"),
    ]);
    expect(within(options[0] as HTMLElement).getByText("Eggs")).toBeInTheDocument();
    await userEvent.keyboard("{ArrowDown}{Enter}");

    expect(screen.getByRole("cell", { name: "Lemon juice" })).toBeInTheDocument();
    const amount = screen.getByRole("textbox", { name: "Green chillies amount" });
    await userEvent.clear(amount);
    await userEvent.type(amount, "1");
    expect(screen.getByText("was 2")).toBeInTheDocument();

    const changes = screen.getByRole("region", { name: "Your changes" });
    expect(
      within(changes).getByText("Green chillies 2 piece → 1 piece"),
    ).toBeInTheDocument();
    expect(within(changes).getByText("Lemon juice 1 tsp")).toBeInTheDocument();
    expect(
      await screen.findByText("Lemon juice isn’t used in any step"),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText(/saved/)).toBeInTheDocument();
    const sent = (saved[0] as { document: RecipeDocument }).document;
    expect(sent.ingredients).toEqual([
      { id: "carrot", amount: 4, unit: "medium" },
      { id: "green-chillies", amount: 1, unit: "piece" },
      { id: "lemon-juice", amount: 1, unit: "tsp" },
    ]);
    const put = vi.mocked(fetch).mock.calls.find(([, init]) => init?.method === "PUT");
    expect((put?.[1] as RequestInit).headers).toMatchObject({
      "Content-Type": "application/json",
    });
  });

  it("lets a reviewer confirm a looser line", async () => {
    const ticked: unknown[] = [];
    serve({
      ...base("reviewer", "reviewer@example.com"),
      [`GET /api/changesets/${SET}`]: detail(),
      [`GET /api/recipes/${ID}`]: published,
      [`POST /api/changesets/${SET}/ticks`]: {
        answer: (body: unknown) => {
          ticked.push(body);
          return detail([
            {
              line: `${ID}:no longer lists dairy`,
              actor: "reviewer@example.com",
              at: "2026-12-09T16:57:00Z",
              reason: "",
            },
          ]);
        },
      },
    });
    show(`/changesets/${SET}`);

    expect(
      await screen.findByRole("heading", { name: "Audit follow-ups, 9 Dec" }),
    ).toBeInTheDocument();
    const safety = screen.getByRole("region", { name: "Food safety" });
    expect(within(safety).getByText("now lists tree-nuts")).toBeInTheDocument();
    expect(within(safety).getByText("No tick needed")).toBeInTheDocument();
    await userEvent.click(within(safety).getByRole("checkbox"));
    expect(await within(safety).findByText("Confirmed")).toBeInTheDocument();
    expect(ticked).toEqual([{ line: `${ID}:no longer lists dairy`, reason: "" }]);
    expect(screen.getByRole("listitem", { current: "step" })).toHaveTextContent(
      "Publish",
    );
  });

  it("does not let a reviewer confirm their own change", async () => {
    serve({
      ...base("reviewer", "writer@example.com"),
      [`GET /api/changesets/${SET}`]: detail(),
      [`GET /api/recipes/${ID}`]: published,
    });
    show(`/changesets/${SET}`);
    expect(
      await screen.findByText("You wrote this change; another reviewer confirms it"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("asks the owner for a reason on their own change", async () => {
    serve({
      ...base("owner", "writer@example.com"),
      [`GET /api/changesets/${SET}`]: detail(),
      [`GET /api/recipes/${ID}`]: published,
    });
    show(`/changesets/${SET}`);
    const box = await screen.findByRole("checkbox");
    expect(box).toBeDisabled();
    await userEvent.type(
      screen.getByRole("textbox", { name: "Why this change is right" }),
      "ghee was the only dairy",
    );
    expect(box).toBeEnabled();
  });

  it("keeps Publish off while recipes still come from Git", async () => {
    serve({
      ...base("publisher", "publisher@example.com"),
      [`GET /api/changesets/${SET}`]: detail([TICK]),
      [`GET /api/recipes/${ID}`]: published,
    });
    show(`/changesets/${SET}`);
    const card = await screen.findByRole("region", { name: "Publish" });
    expect(within(card).getByRole("button", { name: "Publish 1 recipe" })).toBeDisabled();
    expect(within(card).getByText(/Publishing turns on once recipes stop/)).toBeVisible();
    expect(screen.getByText("Turns on after the switch from Git")).toBeInTheDocument();
  });

  it("asks the publisher to publish and shows the request", async () => {
    const asked: unknown[] = [];
    serve({
      ...base("publisher", "publisher@example.com"),
      [`GET /api/changesets/${SET}`]: detail([TICK], { publishing_on: true }),
      [`GET /api/recipes/${ID}`]: published,
      [`POST /api/changesets/${SET}/publish`]: {
        answer: (body: unknown) => {
          asked.push(body);
          return detail([TICK], { publishing_on: true, requests: [REQUEST] });
        },
      },
    });
    show(`/changesets/${SET}`);
    const card = await screen.findByRole("region", { name: "Publish" });
    expect(
      within(card).getByText("1 of 1, by a reviewer who didn’t write the change."),
    ).toBeVisible();
    await userEvent.click(within(card).getByRole("button", { name: "Publish 1 recipe" }));

    const timeline = await screen.findByRole("region", { name: "What happened" });
    expect(within(timeline).getByText("Publish requested")).toBeVisible();
    expect(within(timeline).getByText("Waiting for the publisher")).toBeVisible();
    // While it waits, a publisher can start the job again: a failed start
    // or a run refused during a deploy is never stuck.
    const again = within(card).getByRole("button", { name: "Start again" });
    expect(again).toBeEnabled();
    await userEvent.click(again);
    await waitFor(() => {
      expect(asked).toEqual([{ reason: "" }, { reason: "" }]);
    });
  });

  it("asks the owner for a reason to publish their own change", async () => {
    serve({
      ...base("owner", "writer@example.com"),
      [`GET /api/changesets/${SET}`]: detail([TICK], { publishing_on: true }),
      [`GET /api/recipes/${ID}`]: published,
    });
    show(`/changesets/${SET}`);
    const card = await screen.findByRole("region", { name: "Publish" });
    const button = within(card).getByRole("button", { name: "Publish 1 recipe" });
    expect(button).toBeDisabled();
    await userEvent.type(
      within(card).getByRole("textbox", {
        name: "Why it’s right to publish your own change",
      }),
      "one-person team",
    );
    expect(button).toBeEnabled();
  });

  it("shows why the publisher refused", async () => {
    serve({
      ...base("publisher", "publisher@example.com"),
      [`GET /api/changesets/${SET}`]: detail([TICK], {
        publishing_on: true,
        requests: [
          {
            ...REQUEST,
            status: "refused",
            started_at: "2026-12-09T17:04:05Z",
            finished_at: "2026-12-09T17:04:07Z",
            outcome: "Refused: the looser lines changed since review.",
          },
        ],
      }),
      [`GET /api/recipes/${ID}`]: published,
    });
    show(`/changesets/${SET}`);
    const timeline = await screen.findByRole("region", { name: "What happened" });
    expect(within(timeline).getByText("Publish refused, nothing changed")).toBeVisible();
    expect(
      within(timeline).getByText("Refused: the looser lines changed since review."),
    ).toBeVisible();
    // Refused, so it can be asked again.
    const card = screen.getByRole("region", { name: "Publish" });
    expect(within(card).getByRole("button", { name: "Publish 1 recipe" })).toBeEnabled();
  });

  it("lists changesets with their state and checks", async () => {
    serve({
      ...base("writer", "writer@example.com"),
      "GET /api/changesets": [
        summary,
        { ...summary, id: "x", title: "Paneer notes", status: "open", passed: false },
      ],
    });
    show("/changesets");
    expect(await screen.findByText("Paneer notes")).toBeInTheDocument();
    expect(screen.getByText("Checks failed")).toBeInTheDocument();
    expect(screen.getByText("Submitted", { selector: "span" })).toBeInTheDocument();
    expect(
      screen.getByText("1 looser · 1 stricter · waiting for review"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Changesets/ })).toHaveTextContent("2 open");
  });

  describe("out-of-date drafts", () => {
    const live: Recipe = {
      ...published,
      published_version: 4,
      version: 4,
      document: {
        ...document,
        steps: ["Grate the carrots finely.", "Cover and cook 5 minutes."],
      },
    };
    const behind: Draft = {
      ...draft,
      published_version: 4,
      document: {
        ...document,
        cook_minutes: 12,
        steps: ["Grate the carrots.", "Cook 6 to 7 minutes."],
      },
    };

    it("shows what an update carries over, and updates", async () => {
      const carried: unknown[] = [];
      const checked: unknown[] = [];
      let current: Draft = behind;
      serve({
        ...base("writer", "writer@example.com"),
        [`GET /api/recipes/${ID}`]: live,
        [`GET /api/recipes/${ID}/draft`]: { answer: () => current },
        "GET /api/ingredients": catalog,
        "POST /api/preview": {
          answer: () => ({
            id: ID,
            version: 0,
            name: "x",
            load_error: null,
            problems: [],
            looser: [],
            stricter: [],
            notes: [],
            answers,
          }),
        },
        [`GET /api/recipes/${ID}/draft/3/carry`]: {
          mine: ["cook_minutes"],
          theirs: ["steps.1"],
          both: ["steps.2"],
          conflicts: [{ places: ["steps.2"], published: ["Cover and cook 5 minutes."] }],
        },
        [`POST /api/recipes/${ID}/draft/5/carry/checked`]: {
          answer: (body: unknown) => {
            checked.push(body);
            return undefined;
          },
        },
        [`POST /api/recipes/${ID}/draft/3/carry`]: {
          answer: (body: unknown) => {
            carried.push(body);
            current = {
              ...behind,
              version: 5,
              based_on: 4,
              document: {
                ...behind.document,
                steps: ["Grate the carrots finely.", "Cook 6 to 7 minutes."],
              },
              carried: {
                from_version: 3,
                onto: 4,
                mine: ["cook_minutes"],
                theirs: ["steps.1"],
                both: ["steps.2"],
                conflicts: [
                  { places: ["steps.2"], published: ["Cover and cook 5 minutes."] },
                ],
                checked: false,
              },
            };
            return { version: 5, mine: [], theirs: [], both: [], conflicts: [] };
          },
        },
      });
      show(`/recipes/${ID}/edit`);
      const notice = await screen.findByRole("region", { name: "Out of date" });
      expect(within(notice).getByText(/published again after you started/)).toBeVisible();
      expect(await within(notice).findByText("Cook time")).toBeVisible();
      expect(within(notice).getByText("Step 1")).toBeVisible();
      expect(within(notice).getByText("Both changed: Step 2")).toBeVisible();
      expect(screen.getByText("● Out of date")).toBeVisible();

      await userEvent.click(within(notice).getByRole("button", { name: "Update to v4" }));

      const updated = await screen.findByRole("region", { name: "Updated" });
      expect(within(updated).getByText("Updated to v4")).toBeVisible();
      expect(carried).toHaveLength(1);
      const note = screen
        .getAllByRole("note")
        .find((n) => n.textContent.includes("v4 also changed this step."));
      if (!note) throw new Error("no note under step 2");
      await userEvent.click(within(note).getByRole("button", { name: "Use v4’s" }));
      expect(screen.getByRole("textbox", { name: "Step 2" })).toHaveValue(
        "Cover and cook 5 minutes.",
      );
      expect(screen.queryByText("v4 also changed this step.")).not.toBeInTheDocument();
      expect(
        within(updated).getByText("Step 2: v4 has “Cover and cook 5 minutes.”"),
      ).toBeVisible();
      expect(within(updated).queryByRole("button", { name: "Done" })).toBeNull();
      await userEvent.click(
        within(updated).getByRole("button", { name: "I’ve looked at each one" }),
      );
      expect(checked).toHaveLength(1);
    });

    it("carries a submitted changeset onto the new versions", async () => {
      const NEW = "0b6c7e1a-2222-4c1e-9a52-0d6c4a1f0b11";
      serve({
        ...base("writer", "writer@example.com"),
        [`GET /api/changesets/${SET}`]: detail([], {
          drafts: [{ ...behind, status: "in_review", changeset_id: SET }],
        }),
        [`GET /api/recipes/${ID}`]: live,
        [`POST /api/changesets/${SET}/carry`]: { id: NEW },
        [`GET /api/changesets/${NEW}`]: detail([], {
          id: NEW,
          title: "Audit follow-ups, 9 Dec (updated)",
          status: "open",
          drafts: [{ ...behind, version: 5, based_on: 4, changeset_id: NEW }],
        }),
      });
      show(`/changesets/${SET}`);
      const notice = await screen.findByRole("region", { name: "Out of date" });
      expect(notice).toHaveTextContent("Carrot Poriyal moved from v2 to v4");
      expect(screen.getByText(/app now shows v4/)).toBeVisible();

      await userEvent.click(
        within(notice).getByRole("button", { name: "Carry onto the new versions" }),
      );

      expect(
        await screen.findByRole("heading", { name: "Audit follow-ups, 9 Dec (updated)" }),
      ).toBeVisible();
    });
  });

  it("lists the publish log, newest first, with where each publish came from", async () => {
    const asked: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        asked.push(url);
        const path = url.split("?")[0];
        if (path === "/api/me")
          return Promise.resolve(
            Response.json({ email: "o@example.com", role: "owner", can_edit: true }),
          );
        if (path === "/api/totals") return Promise.resolve(Response.json(totals));
        if (path === "/api/changesets") return Promise.resolve(Response.json([]));
        if (path === "/api/catalog")
          return Promise.resolve(Response.json({ categories: [], ingredients: [] }));
        return Promise.resolve(
          Response.json([
            {
              counter: 13,
              at: "2026-12-09T21:05:00Z",
              actor: "owner@stovekin.app",
              recipe_count: 2,
              ingredient_count: 0,
              changeset_id: SET,
              changeset_title: "Audit follow-ups, 9 Dec",
              recipes: [
                { id: ID, name: "Carrot Poriyal", version: 4 },
                { id: SET, name: "Vegetable Upma", version: 2 },
              ],
            },
            {
              counter: 11,
              at: "2026-12-09T13:47:00Z",
              actor: "git import",
              recipe_count: 1952,
              ingredient_count: 845,
              changeset_id: null,
              changeset_title: null,
              recipes: [{ id: ID, name: "Carrot Poriyal", version: 1 }],
            },
          ]),
        );
      }),
    );
    show("/publish-log");

    const table = await screen.findByRole("table");
    expect(within(table).getByText("#13")).toBeVisible();
    expect(
      within(table).getByRole("link", { name: "● Audit follow-ups, 9 Dec" }),
    ).toHaveAttribute("href", `/changesets/${SET}`);
    expect(within(table).getByText("Carrot Poriyal v4, Vegetable Upma v2")).toBeVisible();
    expect(within(table).getByText("⎇ Git sync")).toBeVisible();
    expect(within(table).getByText("Carrot Poriyal v1 and 1,951 more")).toBeVisible();
    expect(screen.getByRole("link", { name: /Publish log/ })).toBeVisible();

    await userEvent.selectOptions(screen.getByRole("combobox"), "git");
    await waitFor(() => {
      expect(asked.some((u) => u.includes("source=git"))).toBe(true);
    });
  });

  it("lists the audit log, links each line and filters it", async () => {
    const asked: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        asked.push(url);
        const path = url.split("?")[0];
        if (path === "/api/me")
          return Promise.resolve(
            Response.json({ email: "o@example.com", role: "owner", can_edit: true }),
          );
        if (path === "/api/totals") return Promise.resolve(Response.json(totals));
        if (path === "/api/changesets") return Promise.resolve(Response.json([]));
        if (path === "/api/catalog")
          return Promise.resolve(Response.json({ categories: [], ingredients: [] }));
        if (path === "/api/audit-log/filters")
          return Promise.resolve(
            Response.json({
              people: ["o@example.com", "reviewer@example.com"],
              actions: ["save draft", "publish"],
            }),
          );
        return Promise.resolve(
          Response.json([
            {
              id: 42,
              at: "2027-01-02T12:26:00Z",
              actor: "o@example.com",
              action: "publish",
              entity: "changeset",
              entity_id: SET,
              name: "Drill, 2 Jan",
              version: null,
              before_sha256: null,
              after_sha256: null,
              changeset_id: SET,
              changeset_title: "Drill, 2 Jan",
              detail: { publish: 4, reason: "switch-over drill" },
            },
            {
              id: 41,
              at: "2027-01-02T12:20:00Z",
              actor: "o@example.com",
              action: "save draft",
              entity: "recipe",
              entity_id: ID,
              name: "Carrot Poriyal",
              version: 5,
              before_sha256: null,
              after_sha256: "a".repeat(64),
              changeset_id: SET,
              changeset_title: "Drill, 2 Jan",
              detail: {},
            },
          ]),
        );
      }),
    );
    show("/audit-log");

    const table = await screen.findByRole("table");
    expect(within(table).getByText("Published")).toHaveClass("act", "pub");
    expect(within(table).getByRole("link", { name: "Drill, 2 Jan" })).toHaveAttribute(
      "href",
      `/changesets/${SET}`,
    );
    expect(within(table).getByText("publish #4 · “switch-over drill”")).toBeVisible();
    expect(within(table).getByRole("link", { name: "Carrot Poriyal" })).toHaveAttribute(
      "href",
      `/recipes/${ID}`,
    );
    expect(within(table).getByText("v5 · changeset “Drill, 2 Jan”")).toBeVisible();
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute(
      "href",
      "/api/audit-log.csv?days=30",
    );

    await userEvent.selectOptions(
      await screen.findByRole("combobox", { name: "Person" }),
      "reviewer@example.com",
    );
    await waitFor(() => {
      expect(asked.some((u) => u.includes("person=reviewer%40example.com"))).toBe(true);
    });
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute(
      "href",
      "/api/audit-log.csv?person=reviewer%40example.com&days=30",
    );
  });
});
