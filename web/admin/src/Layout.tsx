import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet } from "react-router";

import { api, ApiError } from "./api";
import { when } from "./format";

function shortDay(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

export function Layout() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const totals = useQuery({ queryKey: ["totals"], queryFn: api.totals });
  const catalog = useQuery({
    queryKey: ["catalog"],
    queryFn: api.catalog,
    enabled: me.isSuccess,
  });
  const open = useQuery({
    queryKey: ["changesets", "open"],
    queryFn: () => api.changesets("open"),
    enabled: me.isSuccess,
  });

  if (me.error instanceof ApiError && me.error.status === 403) {
    return (
      <main className="signin">
        <h1>Not allowed</h1>
        <p>
          You are signed in, but this account has no admin role. Ask the owner to add it.
        </p>
      </main>
    );
  }

  return (
    <div className="shell">
      <aside className="side" aria-label="Admin">
        <div className="logo">
          <span className="mark" aria-hidden="true" />
          <div>
            Stovekin<small>Recipe admin</small>
          </div>
        </div>
        <nav>
          <NavLink to="/" end className="nav">
            Recipes{" "}
            <span className="count">{totals.data?.recipes.toLocaleString() ?? ""}</span>
          </NavLink>
          <NavLink to="/ingredients" className="nav">
            Ingredients{" "}
            <span className="count">
              {catalog.data?.ingredients.length.toLocaleString() ?? ""}
            </span>
          </NavLink>
          <NavLink to="/changesets" className="nav">
            Changesets{" "}
            <span className="count">{open.data ? `${open.data.length} open` : ""}</span>
          </NavLink>
          <NavLink to="/publish-log" className="nav">
            Publish log{" "}
            <span className="count">
              {totals.data?.last_publish ? shortDay(totals.data.last_publish) : ""}
            </span>
          </NavLink>
          {me.data?.role === "owner" ? (
            <NavLink to="/audit-log" className="nav">
              Audit log
            </NavLink>
          ) : null}
        </nav>
        <div className="sidefoot">
          {me.data ? (
            <>
              Signed in as <b>{me.data.email}</b>
              <br />
              Role: {me.data.role} ·{" "}
              {me.data.role === "owner" || me.data.role === "publisher"
                ? "can publish"
                : me.data.can_edit
                  ? "can edit"
                  : "read only"}
            </>
          ) : null}
          <br />
          Last publish {when(totals.data?.last_publish ?? null)}
        </div>
      </aside>
      <main className="main">
        {totals.data && !totals.data.read_only ? (
          <div className="banner live" role="note">
            <span className="dot" aria-hidden="true" />
            <span>
              <b>Recipes publish from here.</b> A published changeset reaches the app
              within a minute. Ingredient drafts can be written and checked here; the
              catalog itself still publishes from Git until its switch-over.
            </span>
          </div>
        ) : (
          <div className="banner" role="note">
            <span className="dot" aria-hidden="true" />
            <span>
              <b>Parallel run.</b> You can write drafts and check changesets here, but
              nothing publishes yet. The recipe files in Git are still the source.
            </span>
          </div>
        )}
        <Outlet />
      </main>
    </div>
  );
}
