// Out-of-date drafts and changesets (approved mockups "editor-stale",
// "editor-updated" and "changeset-stale"). During the parallel run Git keeps
// publishing, so a draft can fall behind the version the app shows; these
// carry its edits onto that version without losing any work.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";

import { api } from "./api";
import { describeConflict, describePlaces } from "./carryModel";
import { Failure } from "./Failure";
import type { ChangesetDetail, Draft } from "./types";

function Places({
  title,
  places,
  both,
}: {
  title: string;
  places: string[];
  both?: boolean;
}) {
  return (
    <div className={both ? "column both" : "column"}>
      <b>{title}</b>
      {places.length ? (
        <ul>
          {describePlaces(places).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : (
        <p>Nothing.</p>
      )}
    </div>
  );
}

export function StaleNotice({
  recipeId,
  name,
  draft,
  dirty,
}: {
  recipeId: string;
  name: string;
  draft: Draft;
  dirty: boolean;
}) {
  const client = useQueryClient();
  const live = draft.published_version;
  const preview = useQuery({
    queryKey: ["carry", recipeId, draft.version, live],
    queryFn: () => api.previewCarry(recipeId, draft.version),
    enabled: !dirty,
  });
  const update = useMutation({
    mutationFn: () => api.carryDraft(recipeId, draft.version),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["draft", recipeId] });
      void client.invalidateQueries({ queryKey: ["changeset"] });
    },
  });
  const restart = useMutation({
    mutationFn: async () => {
      await api.discardDraft(recipeId, draft.version);
      await api.startDraft(recipeId);
    },
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["draft", recipeId] });
      void client.invalidateQueries({ queryKey: ["changeset"] });
    },
  });
  const [sure, setSure] = useState(false);
  const places = preview.data;
  return (
    <section className="notice warn" aria-label="Out of date">
      <div>
        <h2>{name} was published again after you started this draft</h2>
        <p>
          Your draft is based on v{draft.based_on}. The app now shows <b>v{live}</b>. A
          draft can only be submitted on top of the version the app shows.
        </p>
        {dirty ? (
          <p>Save the draft first, then update it.</p>
        ) : places ? (
          <div className="columns">
            <Places title="Your edits, carried over" places={places.mine} />
            <Places title={`v${live}’s changes, kept`} places={places.theirs} />
            {places.both.length ? (
              <div className="column both">
                <b>Both changed: {describePlaces(places.both).join(", ")}</b>
                <ul>
                  <li>Yours is kept.</li>
                  <li>
                    After the update, v{live}’s version of each is shown beside yours, and
                    you look at each one before the draft can be submitted.
                  </li>
                </ul>
              </div>
            ) : null}
          </div>
        ) : (
          <p className="small">Working out what changes…</p>
        )}
        <Failure error={update.error ?? restart.error ?? preview.error} />
      </div>
      <div className="acts">
        <button
          type="button"
          className="btn primary big"
          disabled={dirty || update.isPending || restart.isPending}
          onClick={() => {
            update.mutate();
          }}
        >
          {update.isPending ? "Updating…" : `Update to v${live}`}
        </button>
        {sure ? (
          <button
            type="button"
            className="btn danger"
            disabled={update.isPending || restart.isPending}
            onClick={() => {
              restart.mutate();
            }}
          >
            Discard my edits and start from v{live}
          </button>
        ) : (
          <button
            type="button"
            className="btn quiet"
            onClick={() => {
              setSure(true);
            }}
          >
            Discard and start from v{live}
          </button>
        )}
        <small>Nothing is lost: the update is in the audit log.</small>
      </div>
    </section>
  );
}

export function CarriedNotice({
  draft,
  names,
}: {
  draft: Draft;
  names: Record<string, string>;
}) {
  const client = useQueryClient();
  const [hidden, setHidden] = useState(false);
  const check = useMutation({
    mutationFn: () => api.checkCarry(draft.recipe_id, draft.version),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["draft", draft.recipe_id] });
    },
  });
  const carried = draft.carried;
  if (!carried || carried.onto !== draft.based_on) return null;
  const conflicts = carried.conflicts;
  const open = conflicts.length > 0 && !carried.checked;
  if (hidden && !open) return null;
  const onto = carried.onto;
  return (
    <section className={open ? "notice warn" : "notice ok"} aria-label="Updated">
      <div>
        <h2>Updated to v{onto}</h2>
        <p>
          Your edits are now on top of v{onto}, as draft v{draft.version}
          {draft.changeset_id ? " in the same changeset" : ""}.
          {conflicts.length
            ? ` You and v${String(onto)} both changed the places below. Yours is kept; v${String(onto)}’s is shown so nothing it fixed is lost without you seeing it.`
            : ""}
        </p>
        {conflicts.length ? (
          <ul className="conflicts">
            {conflicts.map((conflict) => (
              <li key={conflict.places.join(" ")}>
                {describeConflict(conflict, onto, names)}
              </li>
            ))}
          </ul>
        ) : null}
        {open ? (
          <p className="small">
            Use v{onto}’s wording where it is better (steps have a button under them),
            then confirm. The draft can’t be submitted until then.
          </p>
        ) : null}
        <Failure error={check.error} />
      </div>
      <div className="acts">
        {open ? (
          <button
            type="button"
            className="btn primary"
            disabled={check.isPending}
            onClick={() => {
              check.mutate();
            }}
          >
            I’ve looked at each one
          </button>
        ) : (
          <button
            type="button"
            className="btn quiet"
            onClick={() => {
              setHidden(true);
            }}
          >
            Done
          </button>
        )}
      </div>
    </section>
  );
}

/** Under a step that both the draft and the newer version changed. */
export function BothChanged({
  version,
  theirs,
  onUse,
}: {
  version: number;
  theirs: string;
  onUse: () => void;
}) {
  return (
    <div className="stepnote" role="note">
      <span>
        <b>v{version} also changed this step.</b> v{version} says: <q>{theirs}</q>
      </span>
      <button type="button" className="btn quiet" onClick={onUse}>
        Use v{version}’s
      </button>
    </div>
  );
}

export function StaleChangeset({ detail }: { detail: ChangesetDetail }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const behind = detail.drafts.filter((d) => d.based_on !== d.published_version);
  const carry = useMutation({
    mutationFn: () => api.carryChangeset(detail.id),
    onSuccess: async (made) => {
      await client.invalidateQueries({ queryKey: ["changesets"] });
      void client.invalidateQueries({ queryKey: ["changeset", detail.id] });
      void navigate(`/changesets/${made.id}`);
    },
  });
  if (!behind.length || detail.status !== "submitted") return null;
  const moved = behind.map(
    (d) =>
      `${d.document.name} moved from v${String(d.based_on)} to v${String(d.published_version)}`,
  );
  const current = detail.drafts
    .filter((d) => !behind.includes(d))
    .map((d) => d.document.name);
  return (
    <section className="notice warn" aria-label="Out of date">
      <div>
        <h2>
          {behind.length === 1 ? "A recipe" : "Recipes"} in this changeset{" "}
          {behind.length === 1 ? "was" : "were"} published again after it was submitted
        </h2>
        <p>
          {moved.join("; ")}.{" "}
          {current.length
            ? `${current.join(", ")} ${current.length === 1 ? "is" : "are"} still current. `
            : ""}
          This changeset can’t be published as it is.
        </p>
        <p>
          Submitted drafts are frozen, so the update opens a new changeset,{" "}
          <b>“{detail.title} (updated)”</b>, with every draft carried onto the version the
          app shows, and withdraws this one. The checks run again, and the reviewer’s
          ticks don’t carry over: the new changeset is reviewed again.
        </p>
        <Failure error={carry.error} />
      </div>
      <div className="acts">
        <button
          type="button"
          className="btn primary big"
          disabled={carry.isPending}
          onClick={() => {
            carry.mutate();
          }}
        >
          {carry.isPending ? "Carrying…" : "Carry onto the new versions"}
        </button>
        <small>
          Whoever opened it, or a reviewer.
          <br />
          This changeset stays in the list as withdrawn.
        </small>
      </div>
    </section>
  );
}
