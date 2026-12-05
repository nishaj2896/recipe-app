import { QueryClient } from "@tanstack/react-query";

import {
  forgetUnavailable,
  keepSummaries,
  pagesOf,
  readSummaries,
  storePage,
} from "./savedSummaries";

test("splits ids into pages, in order", () => {
  expect(pagesOf([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]]);
  expect(pagesOf([], 50)).toEqual([]);
  expect(
    pagesOf(
      Array.from({ length: 50 }, (_, i) => i),
      50,
    ),
  ).toHaveLength(1);
  expect(
    pagesOf(
      Array.from({ length: 51 }, (_, i) => i),
      50,
    ),
  ).toHaveLength(2);
});

describe("the per-recipe cache", () => {
  const summary = (id: string) => ({
    id,
    name: id,
    total_minutes: 10,
    courses: [],
    diet: "vegan" as const,
    jain: false,
    allergens: [],
    ingredient_ids: [],
    gluten_free_oats: false,
    image: null,
    plan_ahead: null,
  });

  test("asks only for what it doesn't know yet, in order and once each", () => {
    const client = new QueryClient();
    expect(readSummaries(client, ["a", "b", "a"]).missing).toEqual(["a", "b"]);

    storePage(client, ["a", "b"], [summary("a")]);

    const { byId, missing } = readSummaries(client, ["c", "b", "a"]);
    expect(missing).toEqual(["c"]);
    expect(byId.get("a")?.name).toBe("a");
    // Left out of the answer: no recipe right now, and not asked for again.
    expect(byId.get("b")).toBeNull();
  });

  test("keeps what it learned for the whole visit", () => {
    const client = new QueryClient();
    keepSummaries(client);
    storePage(client, ["a"], [summary("a")]);
    expect(client.getQueryCache().find({ queryKey: ["recipe-card", "a"] })?.gcTime).toBe(
      Infinity,
    );
  });

  test("asks again for a recipe that was unavailable, once forgotten", () => {
    const client = new QueryClient();
    storePage(client, ["a", "b"], [summary("a")]);

    forgetUnavailable(client);

    expect(readSummaries(client, ["a", "b"]).missing).toEqual(["b"]);
  });
});
