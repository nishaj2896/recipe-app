import { type QueryClient, useQueries, useQueryClient } from "@tanstack/react-query";

import { ApiError, api, type PairCard } from "./client";

/**
 * Saved recipes for the cookbook list (ADR-0019). The Stovekin phone app has
 * a copy of this file: keep the two the same, apart from the API address
 * check there.
 */

/** The most ids one `GET /recipes/cards` takes (ADR-0019 rule 2). */
export const CARDS_PAGE = 50;

/** Where one saved recipe's summary is kept: null when the API has none. */
const summaryKey = (id: string) => ["recipe-card", id] as const;

/** `ids` in pages of `size`, in order. */
export function pagesOf<T>(ids: readonly T[], size: number): T[][] {
  const pages: T[][] = [];
  for (let at = 0; at < ids.length; at += size) pages.push(ids.slice(at, at + size));
  return pages;
}

/**
 * Keeps saved recipes' summaries for the whole visit: a recipe never
 * changes within one. Call once, where the query client is made.
 */
export function keepSummaries(client: QueryClient): void {
  client.setQueryDefaults(["recipe-card"], { gcTime: Infinity, staleTime: Infinity });
}

/**
 * Forgets the recipes the API had no answer for, so the next render asks
 * again: one can be back after a sync. Call when the cookbook opens.
 */
export function forgetUnavailable(client: QueryClient): void {
  client.removeQueries({
    queryKey: ["recipe-card"],
    predicate: (query) => query.state.data === null,
  });
}

/**
 * Keeps each recipe of an answered page under its own id, so the next
 * render needs no request for it: saving or removing a recipe then fetches
 * only what isn't known yet. An id the answer left out is kept as null.
 */
export function storePage(
  client: QueryClient,
  page: readonly string[],
  results: readonly PairCard[],
): void {
  const found = new Map(results.map((summary) => [summary.id, summary]));
  for (const id of page) client.setQueryData(summaryKey(id), found.get(id) ?? null);
}

/** What's known for each id, and the ids still to ask for, in order. */
export function readSummaries(client: QueryClient, ids: readonly string[]) {
  const byId = new Map<string, PairCard | null>();
  const missing: string[] = [];
  // Repeats would count toward the 50 (ADR-0019 rule 2).
  for (const id of new Set(ids)) {
    const known = client.getQueryData<PairCard | null>(summaryKey(id));
    if (known === undefined) missing.push(id);
    else byId.set(id, known);
  }
  return { byId, missing };
}

async function fetchPage(page: readonly string[]): Promise<PairCard[]> {
  const { data, error, response } = await api.GET("/api/v1/recipes/cards", {
    params: { query: { ids: [...page] } },
  });
  if (!response.ok || error)
    throw new ApiError("could not load the saved recipes", response.status);
  return data.results;
}

/**
 * The saved recipes, asked for in pages of 50 in the order given (newest
 * first, so the top of the list loads first). Each id maps to its summary,
 * to null when the API has no recipe for it right now (it stays saved,
 * ADR-0006 rule 5), or is absent while it loads; `failed` holds the ids
 * whose page failed.
 */
export function useSavedSummaries(ids: readonly string[]) {
  const client = useQueryClient();
  const { byId, missing } = readSummaries(client, ids);
  const pages = pagesOf(missing, CARDS_PAGE);
  const results = useQueries({
    queries: pages.map((page) => ({
      queryKey: ["recipe-cards", page],
      queryFn: async () => {
        const results = await fetchPage(page);
        storePage(client, page, results);
        return results;
      },
    })),
  });
  const failed = new Set<string>();
  pages.forEach((page, index) => {
    // Reading `status`, not only `isError`, is what re-renders this on
    // success: query results only notify on the fields read. The answer
    // itself is read from the per-recipe cache above.
    if (results[index]?.status === "error") for (const id of page) failed.add(id);
  });
  return { byId, failed };
}
