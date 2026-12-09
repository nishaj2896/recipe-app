import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { api } from "./api";
import { CUISINE_SLUGS, cuisineName, photoUrl, when, words } from "./format";
import { StatusChip } from "./StatusChip";

const PAGE = 50;

export function RecipeList() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const cuisine = params.get("cuisine") ?? "";
  const offset = Math.max(0, Number(params.get("from") ?? 0) || 0);
  const [typed, setTyped] = useState(q);

  // Searches a quarter of a second after the last key, not on every key.
  useEffect(() => {
    if (typed === q) return;
    const timer = window.setTimeout(() => {
      setParams(
        (now) => {
          const next = new URLSearchParams(now);
          if (typed.trim()) next.set("q", typed);
          else next.delete("q");
          next.delete("from");
          return next;
        },
        { replace: true },
      );
    }, 250);
    return () => {
      window.clearTimeout(timer);
    };
  }, [typed, q, setParams]);

  const totals = useQuery({ queryKey: ["totals"], queryFn: api.totals });
  const page = useQuery({
    queryKey: ["recipes", q, cuisine, offset],
    queryFn: () => api.recipes(q, cuisine, offset),
    placeholderData: keepPreviousData,
  });

  const choose = (key: string, value: string) => {
    setParams((now) => {
      const next = new URLSearchParams(now);
      if (value) next.set(key, value);
      else next.delete(key);
      if (key !== "from") next.delete("from");
      return next;
    });
  };

  const total = page.data?.total ?? 0;
  const shown = page.data?.recipes ?? [];

  return (
    <>
      <header className="head">
        <div>
          <h1>Recipes</h1>
          <p className="sub">
            {totals.data
              ? `${totals.data.recipes.toLocaleString()} published · ${totals.data.drafts} drafts · last change ${when(totals.data.last_publish)}${totals.data.last_actor ? ` by ${totals.data.last_actor}` : ""}`
              : " "}
          </p>
        </div>
        <div className="actions">
          <button type="button" className="btn" disabled title="Comes with phase 3">
            ＋ New draft
          </button>
        </div>
      </header>

      <div className="tools">
        <label className="search">
          <span aria-hidden="true">⌕</span>
          <input
            type="search"
            placeholder="Search by name or other name"
            aria-label="Search recipes"
            value={typed}
            maxLength={100}
            onChange={(event) => {
              setTyped(event.target.value);
            }}
          />
        </label>
        <label className="filter">
          <span>Cuisine</span>
          <select
            value={cuisine}
            onChange={(event) => {
              choose("cuisine", event.target.value);
            }}
          >
            <option value="">Any</option>
            {CUISINE_SLUGS.map((slug) => (
              <option key={slug} value={slug}>
                {cuisineName(slug)}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="card tablewrap">
        {page.isError ? (
          <p className="empty" role="alert">
            The recipes didn’t load. Reload the page to try again.
          </p>
        ) : (
          <table aria-busy={page.isFetching}>
            <thead>
              <tr>
                <th scope="col">Recipe</th>
                <th scope="col">Cuisine</th>
                <th scope="col">Course</th>
                <th scope="col">Version</th>
                <th scope="col">Last change</th>
                <th scope="col">By</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((recipe) => {
                const photo = photoUrl(recipe.id, recipe.photo);
                const pairs = recipe.pairs_with.slice(0, 3).join(", ");
                return (
                  <tr key={recipe.id}>
                    <td>
                      <Link className="rname" to={`/recipes/${recipe.id}`}>
                        {photo ? (
                          <img className="thumb" src={photo} alt="" loading="lazy" />
                        ) : (
                          <span className="thumb none" aria-hidden="true" />
                        )}
                        <span>
                          {recipe.name}
                          {pairs ? <small>Pairs with {pairs}</small> : null}
                        </span>
                      </Link>
                    </td>
                    <td>{cuisineName(recipe.cuisine)}</td>
                    <td>{recipe.courses.map(words).join(", ")}</td>
                    <td className="v">v{recipe.version}</td>
                    <td>{when(recipe.published_at)}</td>
                    <td>{recipe.publisher ?? ""}</td>
                    <td>
                      {/* A live recipe's row is its published version. */}
                      <StatusChip
                        status={recipe.status === "live" ? "published" : recipe.status}
                      />
                    </td>
                  </tr>
                );
              })}
              {page.isSuccess && shown.length === 0 ? (
                <tr>
                  <td colSpan={7} className="empty">
                    No recipe matches{q ? ` “${q}”` : ""}.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        )}
      </div>

      <footer className="foot">
        <span>
          {page.isSuccess && total > 0
            ? `${(offset + 1).toLocaleString()}–${(offset + shown.length).toLocaleString()} of ${total.toLocaleString()} recipes${q ? ` matching “${q}”` : ""}`
            : ""}
        </span>
        <span className="pager">
          <button
            type="button"
            className="btn"
            disabled={offset === 0}
            onClick={() => {
              choose("from", offset - PAGE > 0 ? String(offset - PAGE) : "");
            }}
          >
            Previous
          </button>
          <button
            type="button"
            className="btn"
            disabled={offset + PAGE >= total}
            onClick={() => {
              choose("from", String(offset + PAGE));
            }}
          >
            Next
          </button>
        </span>
      </footer>
    </>
  );
}
