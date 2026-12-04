import { useInfiniteQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { MAX_HIDDEN, useDevice } from "../store/device";
import type { FullSearchRequest, SearchRequest } from "./searchRequest";

/** Cursor problems the API answers with 422: the deck starts over. */
const CURSOR_PROBLEMS = new Set(["/problems/cursor-expired", "/problems/invalid-cursor"]);

/**
 * Every id the app sent is missing from the catalog of the server that
 * answered: after a catalog update, servers restart one by one, so one can
 * lag behind the catalog the app loaded for a minute (ADR-0014 rule 9).
 */
const UNKNOWN_INGREDIENT = "/problems/unknown-ingredient";

/** The longest a busy server can make the deck wait before "Try again". */
const MAX_WAIT_SECONDS = 30;

export class SearchError extends Error {
  /**
   * `waitSeconds` is set when the API answered 503 (ADR-0013 rule 1): it is
   * up but can't search right now, and asks clients to wait that long.
   * `catalogUpdating` is set when the server doesn't know an ingredient yet.
   */
  constructor(
    readonly cursorRefused: boolean,
    readonly waitSeconds: number | null = null,
    readonly catalogUpdating = false,
  ) {
    super(cursorRefused ? "the next deck's cursor was refused" : "the search failed");
  }
}

/**
 * Retry-After in whole seconds, between 1 and MAX_WAIT_SECONDS. The API
 * always sends seconds; a missing or odd value (an HTTP date, say) waits 2.
 */
export function retryAfterSeconds(header: string | null): number {
  const seconds = header !== null && /^\d+$/.test(header.trim()) ? Number(header) : 2;
  return Math.min(Math.max(seconds, 1), MAX_WAIT_SECONDS);
}

/**
 * The decks for one search, 20 cards each, fetched one at a time. Each fetch
 * sends the hidden list as it is then, so a recipe skipped on this deck never
 * comes back on the next one; the cursor ignores the hidden list, so that's
 * allowed (ADR-0003 rule 9).
 */
export function useDeck(search: SearchRequest | null, round: number) {
  return useInfiniteQuery({
    queryKey: ["deck", search, round],
    enabled: search !== null,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) => {
      if (!search) throw new SearchError(false);
      const { data, error, response } = await api.POST("/api/v1/recipes/search", {
        // The badge filters are left out when off; the API defaults them to false.
        body: {
          ...search,
          hidden_recipe_ids: useDevice.getState().hidden.slice(-MAX_HIDDEN),
          cursor: pageParam,
        } as FullSearchRequest,
      });
      if (data) return data;
      if (response.status === 503) {
        throw new SearchError(
          false,
          retryAfterSeconds(response.headers.get("retry-after")),
        );
      }
      // The types promise a problem body, but a proxy's non-JSON error page
      // reaches us as no body at all, so read the type defensively.
      const type = (error as { type?: string } | undefined)?.type;
      if (type === UNKNOWN_INGREDIENT) throw new SearchError(false, null, true);
      throw new SearchError(
        pageParam !== null && type !== undefined && CURSOR_PROBLEMS.has(type),
      );
    },
    getNextPageParam: (page) => page.next_cursor,
    // A deck is dealt once: refetching would reshuffle cards under the finger.
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });
}
