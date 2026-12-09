// The changesets list (approved mockup "changesets").

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { api } from "./api";
import { changesetChip, checksLine } from "./editModel";
import { Failure } from "./Failure";
import { when } from "./format";

const STATUSES = [
  ["open", "Open"],
  ["submitted", "Submitted"],
  ["withdrawn", "Withdrawn"],
  ["published", "Published"],
  ["all", "All"],
] as const;

export function Changesets() {
  const [status, setStatus] = useState<string>("open");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const client = useQueryClient();
  const navigate = useNavigate();
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const list = useQuery({
    queryKey: ["changesets", status],
    queryFn: () => api.changesets(status),
  });
  const create = useMutation({
    mutationFn: () => api.openChangeset(title),
    onSuccess: ({ id }) => {
      void client.invalidateQueries({ queryKey: ["changesets"] });
      void navigate(`/changesets/${id}`);
    },
  });

  const shown = (list.data ?? []).filter((c) =>
    c.title.toLowerCase().includes(q.trim().toLowerCase()),
  );

  return (
    <>
      <header className="head">
        <div>
          <h1>Changesets</h1>
          <p className="sub">
            A changeset groups recipe edits that are checked, reviewed and (from phase 3a)
            published together.
          </p>
        </div>
        <div className="actions">
          {me.data?.can_edit ? (
            creating ? (
              <form
                className="pick"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (title.trim()) create.mutate();
                }}
              >
                <input
                  className="titlein"
                  aria-label="Title"
                  placeholder="Title, e.g. Audit follow-ups, 9 Dec"
                  maxLength={200}
                  value={title}
                  autoFocus
                  onChange={(e) => {
                    setTitle(e.target.value);
                  }}
                />
                <button
                  type="submit"
                  className="btn primary"
                  disabled={!title.trim() || create.isPending}
                >
                  Create
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setCreating(false);
                  }}
                >
                  Cancel
                </button>
              </form>
            ) : (
              <button
                type="button"
                className="btn primary"
                onClick={() => {
                  setCreating(true);
                }}
              >
                New changeset
              </button>
            )
          ) : null}
        </div>
      </header>
      <Failure error={create.error} />

      <div className="tools">
        <label className="search">
          <span aria-hidden="true">⌕</span>
          <span className="visually-hidden">Search changesets</span>
          <input
            placeholder="Search changesets"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
            }}
          />
        </label>
        <label className="filter">
          <span>Status</span>
          <select
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
            }}
          >
            {STATUSES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="card tablewrap">
        <table aria-busy={list.isFetching}>
          <thead>
            <tr>
              <th scope="col">Changeset</th>
              <th scope="col">Status</th>
              <th scope="col">Checks</th>
              <th scope="col">Updated</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((c) => {
              const chip = changesetChip(c);
              return (
                <tr key={c.id}>
                  <td>
                    <Link className="rname" to={`/changesets/${c.id}`}>
                      <span>
                        {c.title}
                        <small>
                          {c.recipe_count} {c.recipe_count === 1 ? "recipe" : "recipes"} ·
                          by {c.author}
                        </small>
                      </span>
                    </Link>
                  </td>
                  <td>
                    <span className={`chip ${chip.tone}`}>{chip.label}</span>
                  </td>
                  <td>{checksLine(c)}</td>
                  <td className="muted">{when(c.updated_at)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {list.isError ? (
          <p className="empty" role="alert">
            The changesets didn’t load. Reload the page to try again.
          </p>
        ) : list.data && shown.length === 0 ? (
          <p className="empty">No changesets here yet.</p>
        ) : null}
      </div>
    </>
  );
}
