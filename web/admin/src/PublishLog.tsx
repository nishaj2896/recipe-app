// Every change to what the app shows (approved mockup "publish-log"),
// newest first, from publish_log. Nothing here can be edited.

import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";

import { api } from "./api";
import { when } from "./format";
import type { PublishLogEntry } from "./types";

const BACKUP_RUNS =
  "https://github.com/nishaj2896/recipe-app/actions/workflows/publish-backup.yml";
const PAGE = 50;

function Recipes({ entry }: { entry: PublishLogEntry }) {
  const named = entry.recipes.map((r) => `${r.name} v${String(r.version)}`);
  const more = entry.recipe_count - entry.recipes.length;
  const count = `${entry.recipe_count.toLocaleString()} ${entry.recipe_count === 1 ? "recipe" : "recipes"}`;
  return (
    <>
      {count}
      {entry.ingredient_count ? ` · ${String(entry.ingredient_count)} ingredients` : ""}
      <small>
        {named.join(", ")}
        {more > 0 ? ` and ${more.toLocaleString()} more` : ""}
      </small>
    </>
  );
}

export function PublishLog() {
  const [typed, setTyped] = useState("");
  const [recipe, setRecipe] = useState("");
  const [source, setSource] = useState("");

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setRecipe(typed.trim());
    }, 250);
    return () => {
      window.clearTimeout(timer);
    };
  }, [typed]);

  const log = useInfiniteQuery({
    queryKey: ["publish-log", recipe, source],
    queryFn: ({ pageParam }) => api.publishLog(recipe, source, pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) =>
      last.length === PAGE ? last[last.length - 1]?.counter : undefined,
    placeholderData: keepPreviousData,
  });
  const entries = log.data?.pages.flat() ?? [];

  return (
    <>
      <header className="head">
        <div>
          <h1>Publish log</h1>
          <p className="sub">
            Every change to what the app shows, newest first. Nothing here can be edited.
          </p>
        </div>
      </header>

      <div className="tools">
        <label className="search">
          <span aria-hidden="true">⌕</span>
          <input
            type="search"
            placeholder="Find a recipe in the log"
            aria-label="Find a recipe in the log"
            value={typed}
            maxLength={100}
            onChange={(event) => {
              setTyped(event.target.value);
            }}
          />
        </label>
        <label className="filter">
          <span>Source</span>
          <select
            value={source}
            onChange={(event) => {
              setSource(event.target.value);
            }}
          >
            <option value="">All</option>
            <option value="changeset">Changesets</option>
            <option value="git">Git sync</option>
          </select>
        </label>
      </div>

      <div className="card tablewrap">
        {log.isError ? (
          <p className="empty" role="alert">
            The publish log didn’t load. Reload the page to try again.
          </p>
        ) : log.isPending ? (
          <p className="empty">Loading…</p>
        ) : entries.length === 0 ? (
          <p className="empty">Nothing in the log matches.</p>
        ) : (
          <table className="loglist" aria-busy={log.isFetching}>
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">When</th>
                <th scope="col">Source</th>
                <th scope="col">Recipes</th>
                <th scope="col">By</th>
                <th scope="col">Backup</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.counter}>
                  <td className="counter">#{entry.counter}</td>
                  <td>{when(entry.at)}</td>
                  <td>
                    {entry.changeset_id ? (
                      <Link className="src cs" to={`/changesets/${entry.changeset_id}`}>
                        ● {entry.changeset_title}
                      </Link>
                    ) : (
                      <span className="src git">⎇ Git sync</span>
                    )}
                    <small>
                      {entry.changeset_id ? "changeset" : "recipe files on main"}
                    </small>
                  </td>
                  <td>
                    <Recipes entry={entry} />
                  </td>
                  <td className="muted">{entry.actor}</td>
                  <td>
                    {entry.changeset_id ? (
                      <>
                        Saved after publish
                        <small>
                          <a href={BACKUP_RUNS} target="_blank" rel="noreferrer noopener">
                            See the backup runs
                          </a>
                        </small>
                      </>
                    ) : (
                      <span className="muted">Nightly backup</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {log.hasNextPage ? (
        <p className="more">
          <button
            type="button"
            className="btn"
            disabled={log.isFetchingNextPage}
            onClick={() => {
              void log.fetchNextPage();
            }}
          >
            {log.isFetchingNextPage ? "Loading…" : "Show older"}
          </button>
        </p>
      ) : null}
      <p className="sub logfoot">
        Git syncs are covered by the nightly backup. Each publish from a changeset saves
        its own backup (kept 30 days) and one commit to the private mirror.
      </p>
    </>
  );
}
