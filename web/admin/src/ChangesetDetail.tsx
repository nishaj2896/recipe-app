// One changeset (approved mockup "changeset"): its check report, the
// food-safety lines a reviewer must confirm, and its recipes.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError } from "./api";
import { changesetChip, changesOf } from "./editModel";
import { Failure } from "./Failure";
import { StaleChangeset } from "./Carry";
import {
  IngredientMembers,
  IngredientSafety,
  NutritionMoves,
} from "./IngredientSections";
import { plural } from "./ingredientModel";
import { PublishCard, Timeline } from "./Publish";
import { gates, inFlight } from "./publishModel";
import { cuisineName, photoUrl, when, words } from "./format";
import type { ChangesetDetail as Detail, Draft, Me, RecipeCheck, Tick } from "./types";

const REVIEWERS = new Set(["owner", "publisher", "reviewer"]);

export function ChangesetDetail() {
  const { id = "" } = useParams();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const found = useQuery({
    queryKey: ["changeset", id],
    queryFn: () => api.changeset(id),
    // While the publisher works on a request, follow it.
    refetchInterval: (query) =>
      query.state.data && inFlight(query.state.data) ? 3000 : false,
  });
  const refresh = (next?: Detail) => {
    if (next) client.setQueryData(["changeset", id], next);
    else void client.invalidateQueries({ queryKey: ["changeset", id] });
    void client.invalidateQueries({ queryKey: ["changesets"] });
    void client.invalidateQueries({ queryKey: ["draft"] });
  };
  const run = useMutation({
    mutationFn: (what: "check" | "submit" | "withdraw") =>
      what === "check"
        ? api.check(id)
        : what === "submit"
          ? api.submit(id)
          : api.withdraw(id),
    onSuccess: (next) => {
      refresh(next ?? undefined);
    },
    // A refused submit still stored its report: show it.
    onError: () => {
      refresh();
    },
  });

  if (found.isPending) return <p className="empty">Loading…</p>;
  if (found.isError) {
    const missing = found.error instanceof ApiError && found.error.status === 404;
    return (
      <p className="empty" role="alert">
        {missing
          ? "There is no such changeset."
          : "The changeset didn’t load. Reload the page to try again."}
      </p>
    );
  }

  const c = found.data;
  const behind =
    c.status !== "published" &&
    c.status !== "withdrawn" &&
    [...c.drafts, ...c.ingredients].some((d) => d.based_on !== d.published_version);
  const chip = behind ? { label: "● Out of date", tone: "warn" } : changesetChip(c);
  const canEdit = me.data?.can_edit ?? false;
  const report = c.report;
  const entries = report?.recipes ?? [];
  const affected = report?.affected ?? [];
  const looser = [...entries, ...affected].reduce((n, r) => n + r.looser.length, 0);
  const stricter = [...entries, ...affected].reduce((n, r) => n + r.stricter.length, 0);
  const members = c.recipe_count + c.ingredient_count;
  const counted = [
    c.recipe_count || !c.ingredient_count ? plural(c.recipe_count, "recipe") : "",
    c.ingredient_count ? plural(c.ingredient_count, "ingredient") : "",
  ]
    .filter(Boolean)
    .join(", ");
  const ingredientProblems = [
    ...(report?.catalog_problems ?? []).map((p) => ["Catalog", p] as const),
    ...(report?.ingredients ?? []).flatMap((i) =>
      [...i.problems, ...i.clashes].map((p) => [i.name, p] as const),
    ),
    ...affected.flatMap((r) =>
      (r.problems ?? []).map((p) => [r.name, p.message] as const),
    ),
  ];
  const contentOk = report ? report.passed : null;

  return (
    <>
      <nav className="crumb" aria-label="Breadcrumb">
        <Link to="/changesets">Changesets</Link> / {c.title}
      </nav>
      <header className="head">
        <div>
          <h1>{c.title}</h1>
          <p className="sub">
            {counted} · started by {c.author}, {when(c.created_at)}
            {c.checked_at
              ? ` · checked ${when(c.checked_at)}${c.report_current ? "" : " (out of date: something changed since)"}`
              : " · not checked yet"}
          </p>
        </div>
        <div className="actions">
          <span className={`chip ${chip.tone}`}>{chip.label}</span>
          {canEdit && c.status === "open" ? (
            <>
              <AddRecipe
                changeset={c.id}
                onAdded={() => {
                  refresh();
                }}
              />
              <button
                type="button"
                className="btn"
                disabled={!members || run.isPending}
                onClick={() => {
                  run.mutate("check");
                }}
              >
                Check now
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={!members || run.isPending}
                onClick={() => {
                  run.mutate("submit");
                }}
              >
                {run.isPending && run.variables === "submit"
                  ? "Checking…"
                  : "Submit for review"}
              </button>
            </>
          ) : null}
          {canEdit &&
          (c.author === me.data?.email || REVIEWERS.has(me.data?.role ?? "")) &&
          (c.status === "open" || c.status === "submitted") ? (
            <button
              type="button"
              className="btn quiet"
              disabled={run.isPending}
              onClick={() => {
                run.mutate("withdraw");
              }}
            >
              Withdraw
            </button>
          ) : null}
        </div>
      </header>
      <Failure error={run.error} />
      {canEdit && (c.author === me.data?.email || REVIEWERS.has(me.data?.role ?? "")) ? (
        <StaleChangeset detail={c} />
      ) : null}

      <Steps
        status={c.status}
        count={members}
        publishingOn={
          c.publishing_on && (!c.ingredient_count || c.ingredient_publishing_on)
        }
        reviewed={gates(c).every((g) => g.state !== "todo")}
      />

      {c.status === "submitted" ? (
        <PublishCard detail={c} me={me.data} onAsked={refresh} />
      ) : null}
      {c.requests.length ? <Timeline requests={c.requests} /> : null}

      <div className="stats">
        {c.ingredient_count ? (
          <Stat
            label={c.recipe_count ? "Drafts" : "Ingredients"}
            value={c.recipe_count ? String(members) : String(c.ingredient_count)}
            note={`reach ${plural(affected.length + entries.length, "recipe")} with a change`}
          />
        ) : (
          <Stat label="Recipes" value={String(c.recipe_count)} />
        )}
        <Stat
          label="Content checks"
          value={contentOk === null ? "Not run" : contentOk ? "All pass" : "Problems"}
          tone={contentOk === false ? "stop" : undefined}
        />
        <Stat
          label="Looser food rules"
          value={String(looser)}
          note={looser ? (looser === 1 ? "needs a tick" : "need a tick each") : "none"}
          tone={looser ? "warn" : undefined}
        />
        <Stat
          label="Stricter food rules"
          value={String(stricter)}
          note={stricter ? "shown, no tick needed" : "none"}
        />
      </div>

      {report &&
      (report.book_problems.length ||
        entries.some(hasProblems) ||
        ingredientProblems.length) ? (
        <section className="card section" aria-label="Problems">
          <h2>What the checks found</h2>
          <p className="sub">Fix these in the drafts, then check again.</p>
          <ul className="found">
            {report.book_problems.map((p) => (
              <li key={p}>
                <b>Whole book</b> {p}
              </li>
            ))}
            {ingredientProblems.map(([who, p]) => (
              <li key={`${who}:${p}`}>
                <b>{who}</b> {p}
              </li>
            ))}
            {entries.filter(hasProblems).map((entry) => (
              <li key={entry.id}>
                <Link to={`/recipes/${entry.id}/edit`}>
                  <b>{entry.name}</b>
                </Link>{" "}
                {[entry.load_error, ...entry.problems.map((p) => p.message)]
                  .filter(Boolean)
                  .join(" · ")}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {c.ingredient_count ? (
        <>
          <IngredientSafety detail={c} me={me.data} onTicked={refresh} />
          <NutritionMoves detail={c} />
          <IngredientMembers
            detail={c}
            removable={canEdit && c.status === "open"}
            onRemoved={() => {
              refresh();
            }}
          />
        </>
      ) : null}

      {c.ingredient_count && !c.recipe_count ? null : (
        <section className="card section" aria-label="Food safety">
          <h2>Food safety: what the app would answer differently</h2>
          <p className="sub">
            The same check that runs on recipe pull requests today. A looser answer means
            a user with that rule would now see the recipe. Each one needs a reviewer’s
            tick; any later edit clears the ticks.
          </p>
          {!report ? (
            <p className="empty">Run the checks to see this.</p>
          ) : entries.every((e) => !e.looser.length && !e.stricter.length) ? (
            <p className="empty">No food-rule answer would change.</p>
          ) : (
            <table className="safety">
              <thead>
                <tr>
                  <th scope="col">Recipe</th>
                  <th scope="col">Answer after publish</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Reviewer</th>
                </tr>
              </thead>
              <tbody>
                {entries.flatMap((entry) => [
                  ...entry.looser.map((line) => (
                    <tr key={`l-${entry.id}-${line}`}>
                      <td className="v">{entry.name}</td>
                      <td>{line}</td>
                      <td>
                        <span className="chip warn">Looser</span>
                      </td>
                      <td>
                        <TickCell
                          detail={c}
                          entry={entry}
                          line={`${entry.id}:${line}`}
                          me={me.data}
                          onTicked={refresh}
                        />
                      </td>
                    </tr>
                  )),
                  ...entry.stricter.map((line) => (
                    <tr key={`s-${entry.id}-${line}`}>
                      <td className="v">{entry.name}</td>
                      <td>{line}</td>
                      <td>
                        <span className="chip pub">Stricter</span>
                      </td>
                      <td className="muted">No tick needed</td>
                    </tr>
                  )),
                ])}
              </tbody>
            </table>
          )}
        </section>
      )}

      {c.ingredient_count && !c.recipe_count ? null : (
        <section className="card section" aria-label="Recipes">
          <h2>Recipes in this changeset</h2>
          <p className="sub">
            {c.status === "published"
              ? "Each one is now the version the app shows."
              : "Open one to see its full before-and-after."}
          </p>
          {c.drafts.length === 0 ? (
            <p className="empty">
              No recipes yet. Edit a recipe as a draft, then add it here.
            </p>
          ) : (
            <ul className="members">
              {c.drafts.map((draft) => (
                <Member
                  key={draft.recipe_id}
                  draft={draft}
                  removable={canEdit && c.status === "open"}
                  changeset={c.id}
                  onRemoved={() => {
                    refresh();
                  }}
                />
              ))}
            </ul>
          )}
        </section>
      )}
    </>
  );
}

function hasProblems(entry: RecipeCheck): boolean {
  return Boolean(entry.load_error) || entry.problems.length > 0;
}

function Steps({
  status,
  count,
  publishingOn,
  reviewed,
}: {
  status: string;
  count: number;
  publishingOn: boolean;
  reviewed: boolean;
}) {
  // Review is done once every looser line is confirmed on a current report.
  const step =
    status === "open"
      ? 2
      : status === "submitted"
        ? reviewed
          ? 4
          : 3
        : status === "published"
          ? 5
          : 4;
  const items = ["Write", "Submit & check", "Review", "Publish"];
  return (
    <ol className="card rail" aria-label="Progress">
      {items.map((label, index) => {
        const n = index + 1;
        const done = n < step && (n > 1 || count > 0);
        const state = done
          ? "done"
          : n === step && status !== "withdrawn"
            ? "now"
            : "later";
        return (
          <li
            key={label}
            className={state}
            aria-current={state === "now" ? "step" : undefined}
          >
            <span className="n" aria-hidden="true">
              {done ? "✓" : n}
            </span>
            {label}
            {n === 4 && !publishingOn && status !== "published" ? (
              <span className="chip ghost">Turns on after the switch from Git</span>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

function Stat({
  label,
  value,
  note,
  tone,
}: {
  label: string;
  value: string;
  note?: string;
  tone?: string | undefined;
}) {
  return (
    <div className={tone ? `card stat ${tone}` : "card stat"}>
      <span className="label">{label}</span>
      <b>{value}</b>
      {note ? <small>{note}</small> : null}
    </div>
  );
}

function TickCell({
  detail,
  entry,
  line,
  me,
  onTicked,
}: {
  detail: Detail;
  entry: RecipeCheck;
  line: string;
  me: Me | undefined;
  onTicked: (next: Detail) => void;
}) {
  const [reason, setReason] = useState("");
  const tick = useMutation({
    mutationFn: () => api.tick(detail.id, line, reason),
    onSuccess: onTicked,
  });
  const done: Tick | undefined = detail.ticks.find((t) => t.line === line);
  if (done) {
    return (
      <div className="ticked">
        <span className="box on" aria-hidden="true">
          ✓
        </span>
        <div>
          <b>Confirmed</b>
          <small>
            {done.actor} · {when(done.at)}
            {done.reason ? ` · “${done.reason}”` : ""}
          </small>
        </div>
      </div>
    );
  }
  const author = detail.drafts.find((d) => d.recipe_id === entry.id)?.author;
  const reviewer = me ? REVIEWERS.has(me.role) : false;
  const own = me !== undefined && author === me.email;
  const blocked =
    detail.status !== "submitted"
      ? "Can be confirmed once submitted"
      : !detail.report_current
        ? "The report is out of date"
        : !reviewer
          ? "Needs the reviewer role"
          : own && me.role !== "owner"
            ? "You wrote this change; another reviewer confirms it"
            : null;
  if (blocked) {
    return (
      <div className="ticked">
        <span className="box" aria-hidden="true" />
        <div>
          <b>Not confirmed</b>
          <small>{blocked}</small>
        </div>
      </div>
    );
  }
  const needsReason = own;
  return (
    <div className="ticked">
      <label className="tickbox">
        <input
          type="checkbox"
          checked={false}
          disabled={tick.isPending || (needsReason && !reason.trim())}
          onChange={() => {
            tick.mutate();
          }}
        />
        <span>
          <b>Confirm this change</b>
          <small>
            {needsReason
              ? "Your own change: say why it’s right"
              : "Ticking records your name"}
          </small>
        </span>
      </label>
      {needsReason ? (
        <input
          className="reason"
          aria-label="Why this change is right"
          placeholder="e.g. vegan upma is standard with coconut oil"
          maxLength={600}
          value={reason}
          onChange={(e) => {
            setReason(e.target.value);
          }}
        />
      ) : null}
      <Failure error={tick.error} />
    </div>
  );
}

function Member({
  draft,
  removable,
  changeset,
  onRemoved,
}: {
  draft: Draft;
  removable: boolean;
  changeset: string;
  onRemoved: () => void;
}) {
  // The version it was edited from: still the live one until it publishes.
  const published = useQuery({
    queryKey: ["recipe", draft.recipe_id, draft.based_on],
    queryFn: () => api.recipe(draft.recipe_id, draft.based_on),
  });
  const remove = useMutation({
    mutationFn: () => api.removeRecipe(changeset, draft.recipe_id),
    onSuccess: onRemoved,
  });
  const doc = draft.document;
  const photo = photoUrl(draft.recipe_id, doc.image?.version);
  const changes = published.data
    ? changesOf(published.data.document, doc, published.data.ingredient_names)
    : [];
  return (
    <li>
      <Link className="rname" to={`/recipes/${draft.recipe_id}/edit`}>
        {photo ? (
          <img className="thumb" src={photo} alt="" />
        ) : (
          <span className="thumb none" aria-hidden="true" />
        )}
        <span>
          {doc.name}
          <small>
            {cuisineName(doc.cuisine)} · {(doc.courses ?? []).map(words).join(", ")} · v
            {draft.based_on} → {draft.status === "published" ? "published" : "draft"} v
            {draft.version}
            {draft.status !== "published" &&
            draft.based_on !== draft.published_version ? (
              <b className="behind"> · app now shows v{draft.published_version}</b>
            ) : null}
          </small>
        </span>
      </Link>
      <span className="changechips">
        {changes.slice(0, 3).map((change, index) => (
          <span key={index} className={`chip ghost ${change.kind}`}>
            {change.kind === "added" ? "+ " : change.kind === "removed" ? "− " : ""}
            {change.text}
          </span>
        ))}
        {changes.length > 3 ? (
          <span className="chip ghost">+{changes.length - 3} more</span>
        ) : null}
        <Link
          className="btn"
          to={`/recipes/${draft.recipe_id}/compare?from=${draft.based_on}&to=${draft.version}`}
        >
          Compare
        </Link>
        {removable ? (
          <button
            type="button"
            className="btn quiet"
            disabled={remove.isPending}
            onClick={() => {
              remove.mutate();
            }}
          >
            Remove
          </button>
        ) : null}
      </span>
    </li>
  );
}

function AddRecipe({ changeset, onAdded }: { changeset: string; onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const found = useQuery({
    queryKey: ["recipes", q.trim(), "", 0],
    queryFn: () => api.recipes(q.trim(), "", 0),
    enabled: open && q.trim().length >= 2,
  });
  const add = useMutation({
    mutationFn: (recipe: string) => api.addRecipe(changeset, recipe),
    onSuccess: () => {
      setOpen(false);
      setQ("");
      onAdded();
    },
  });
  if (!open) {
    return (
      <button
        type="button"
        className="btn"
        onClick={() => {
          setOpen(true);
        }}
      >
        Add a recipe
      </button>
    );
  }
  return (
    <span className="picker">
      <input
        aria-label="Recipe with a draft"
        placeholder="Recipe with a draft…"
        value={q}
        autoFocus
        onChange={(e) => {
          setQ(e.target.value);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
        }}
      />
      {q.trim().length >= 2 ? (
        <ul className="suggest" role="listbox" aria-label="Recipes">
          {(found.data?.recipes ?? []).slice(0, 6).map((r) => (
            <li
              key={r.id}
              role="option"
              aria-selected={false}
              onMouseDown={(e) => {
                e.preventDefault();
                add.mutate(r.id);
              }}
            >
              <div>
                <b>{r.name}</b>
                <small>{cuisineName(r.cuisine)}</small>
              </div>
            </li>
          ))}
          <li className="hint" aria-hidden="true">
            Only a recipe with a saved draft can join.
          </li>
        </ul>
      ) : null}
      <Failure error={add.error} />
    </span>
  );
}
