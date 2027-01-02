import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { api } from "./api";
import { Failure } from "./Failure";

// "Add to a changeset", beside a recipe or an ingredient draft: pick an open
// changeset or start one, then open it to check and submit.
export function ChangesetBox({
  changesetId,
  dirty,
  add,
  invalidate,
}: {
  changesetId: string | null;
  dirty: boolean;
  add: (changeset: string) => Promise<unknown>;
  invalidate: () => Promise<unknown>;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const open = useQuery({
    queryKey: ["changesets", "open"],
    queryFn: () => api.changesets("open"),
  });
  const [choice, setChoice] = useState("");
  const [title, setTitle] = useState("");
  const put = useMutation({
    mutationFn: async () => {
      const target = choice === "new" ? (await api.openChangeset(title)).id : choice;
      await add(target);
      return target;
    },
    onSuccess: async (target) => {
      await invalidate();
      void client.invalidateQueries({ queryKey: ["changesets"] });
      void navigate(`/changesets/${target}`);
    },
  });

  if (changesetId) {
    return (
      <section className="card box" aria-label="Changeset">
        <h2>Changeset</h2>
        <p className="sub">
          This draft is in a changeset.{" "}
          <Link className="accent" to={`/changesets/${changesetId}`}>
            Open it
          </Link>{" "}
          to check and submit it.
        </p>
      </section>
    );
  }
  const ready = choice && (choice !== "new" || title.trim()) && !dirty;
  return (
    <section className="card box" aria-label="Changeset">
      <h2>Add to a changeset</h2>
      <p className="sub">A changeset is checked, reviewed and later published as one.</p>
      <div className="stack">
        <select
          aria-label="Changeset"
          value={choice}
          onChange={(e) => {
            setChoice(e.target.value);
          }}
        >
          <option value="">Choose a changeset…</option>
          {(open.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.title}
            </option>
          ))}
          <option value="new">New changeset…</option>
        </select>
        {choice === "new" ? (
          <input
            aria-label="New changeset title"
            placeholder="Title, e.g. Audit follow-ups, 9 Dec"
            value={title}
            maxLength={200}
            onChange={(e) => {
              setTitle(e.target.value);
            }}
          />
        ) : null}
        <button
          type="button"
          className="btn"
          disabled={!ready || put.isPending}
          onClick={() => {
            put.mutate();
          }}
        >
          Add to changeset
        </button>
        {dirty ? <small className="sub">Save the draft first.</small> : null}
        <Failure error={put.error} />
      </div>
    </section>
  );
}
