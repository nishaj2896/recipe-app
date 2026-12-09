import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet } from "react-router";

import { api, ApiError } from "./api";
import { when } from "./format";

export function Layout() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const totals = useQuery({ queryKey: ["totals"], queryFn: api.totals });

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
          <span className="nav off" aria-disabled="true">
            Ingredients <span className="soon">Soon</span>
          </span>
          <span className="nav off" aria-disabled="true">
            Audit log <span className="soon">Soon</span>
          </span>
          <span className="nav off" aria-disabled="true">
            Changesets <span className="soon">Phase 3</span>
          </span>
          <span className="nav off" aria-disabled="true">
            Publish <span className="soon">Phase 3</span>
          </span>
        </nav>
        <div className="sidefoot">
          {me.data ? (
            <>
              Signed in as <b>{me.data.email}</b>
              <br />
              Role: {me.data.role} · read only
            </>
          ) : null}
          <br />
          Last publish {when(totals.data?.last_publish ?? null)}
        </div>
      </aside>
      <main className="main">
        <div className="banner" role="note">
          <span className="dot" aria-hidden="true" />
          <span>
            <b>Parallel run.</b> This admin is read only. The recipe files in Git are
            still the source; every merged pull request appears here as a new version.
          </span>
        </div>
        <Outlet />
      </main>
    </div>
  );
}
