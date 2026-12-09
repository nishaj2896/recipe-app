import { useQuery } from "@tanstack/react-query";
import { Fragment } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { api, ApiError } from "./api";
import { allergenName, DIET, ingredientLine, when, words } from "./format";
import type { Answers, FieldChange, Ingredient, Recipe } from "./types";
import { wordDiff, type Piece } from "./wordDiff";

// The fields in the order the recipe files write them (admin/diff.py).
const FIELDS: [string, string][] = [
  ["name", "Name"],
  ["serves", "Serves"],
  ["prep_minutes", "Prep"],
  ["cook_minutes", "Cook"],
  ["plan_ahead", "Plan ahead"],
  ["image", "Photo"],
  ["cuisine", "Cuisine"],
  ["courses", "Courses"],
  ["moods", "Moods"],
  ["weather", "Weather"],
  ["also_known_as", "Also known as"],
  ["pairs_with", "Pairs with"],
];
const LABEL = Object.fromEntries(FIELDS);

export function Compare() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const from = Number(params.get("from")) || 1;
  const to = Number(params.get("to")) || from + 1;

  const comparison = useQuery({
    queryKey: ["compare", id, from, to],
    queryFn: () => api.compare(id, from, to),
  });
  const older = useQuery({
    queryKey: ["recipe", id, from],
    queryFn: () => api.recipe(id, from),
  });
  const newer = useQuery({
    queryKey: ["recipe", id, to],
    queryFn: () => api.recipe(id, to),
  });

  if (comparison.isPending || older.isPending || newer.isPending) {
    return <p className="empty">Loading…</p>;
  }
  if (comparison.isError || older.isError || newer.isError) {
    const error = comparison.error ?? older.error ?? newer.error;
    const missing = error instanceof ApiError && [404, 422].includes(error.status);
    return (
      <p className="empty" role="alert">
        {missing
          ? "There is no such recipe or version."
          : "The comparison didn’t load. Reload the page to try again."}
      </p>
    );
  }

  const data = comparison.data;
  const before = older.data;
  const after = newer.data;
  const names = { ...before.ingredient_names, ...after.ingredient_names };
  const pairs = { ...before.pair_names, ...after.pair_names };
  const versions = after.versions;
  const oldMeta = versions.find((v) => v.version === from);
  const newMeta = versions.find((v) => v.version === to);

  const changed = new Set(data.changes.map((c) => c.field.replace(/\[\d+\]$/, "")));
  const unchanged = FIELDS.filter(
    ([key]) => !changed.has(key) && (key in before.document || key in after.document),
  ).map(([, label]) => label);
  const ingredientChanges = data.changes.filter((c) =>
    c.field.startsWith("ingredients["),
  );
  const stepChanges = data.changes.filter((c) => c.field.startsWith("steps["));
  const ingredientCount = Math.max(
    before.document.ingredients?.length ?? 0,
    after.document.ingredients?.length ?? 0,
  );
  const stepCount = Math.max(
    before.document.steps?.length ?? 0,
    after.document.steps?.length ?? 0,
  );

  const pick = (key: "from" | "to", value: string) => {
    setParams((now) => {
      const next = new URLSearchParams(now);
      next.set(key, value);
      return next;
    });
  };

  const summary = [
    `${data.changes.length} ${data.changes.length === 1 ? "change" : "changes"}`,
    ingredientChanges.length
      ? `${ingredientChanges.length} ingredient${ingredientChanges.length === 1 ? "" : "s"}`
      : "",
    stepChanges.length
      ? `${stepChanges.length} step${stepChanges.length === 1 ? "" : "s"}`
      : "",
    data.safety
      ? data.safety.looser.length + data.safety.stricter.length
        ? "food rule answers changed"
        : "no food rule answer changed"
      : "",
  ].filter(Boolean);

  return (
    <>
      <nav className="crumb" aria-label="Breadcrumb">
        <Link to="/">Recipes</Link> /{" "}
        <Link to={`/recipes/${id}`}>{after.document.name}</Link> / Compare
      </nav>
      <header className="head">
        <div>
          <h1>
            {after.document.name}: v{from} → v{to}
          </h1>
          <p className="sub">{summary.join(" · ")}</p>
        </div>
        <div className="pick">
          <VersionSelect
            label="From"
            value={from}
            recipe={after}
            onPick={(v) => {
              pick("from", v);
            }}
          />
          <span aria-hidden="true">→</span>
          <VersionSelect
            label="To"
            value={to}
            recipe={after}
            onPick={(v) => {
              pick("to", v);
            }}
          />
        </div>
      </header>

      <div className="body">
        <section className="card diff" aria-label="Changes">
          <div className="dh" role="row">
            <div>Field</div>
            <div>
              v{from} ({oldMeta?.status ?? ""})
            </div>
            <div>
              v{to} ({newMeta?.status ?? ""})
            </div>
          </div>
          {unchanged.length ? (
            <div className="fold">{unchanged.join(", ")}: unchanged</div>
          ) : null}
          {data.changes.length === 0 ? (
            <div className="fold">The two versions are identical.</div>
          ) : null}
          {data.changes.map((change) => (
            <ChangeRow key={change.field} change={change} names={names} pairs={pairs} />
          ))}
          {ingredientCount ? (
            <div className="fold">
              {ingredientCount - ingredientChanges.length} of {ingredientCount}{" "}
              ingredients unchanged · {stepCount - stepChanges.length} of {stepCount}{" "}
              steps unchanged
            </div>
          ) : null}
        </section>

        <div className="side-col">
          <section className="card box" aria-label="Food safety">
            <h2>Food safety</h2>
            <Safety data={data.safety} />
            {data.old_answers && data.new_answers ? (
              <AnswerPairs old={data.old_answers} now={data.new_answers} />
            ) : null}
          </section>
          {newMeta ? (
            <section className="card box" aria-label={`About v${to}`}>
              <h2>About v{to}</h2>
              <dl className="meta">
                <div>
                  <dt>Author</dt>
                  <dd>{newMeta.author}</dd>
                </div>
                <div>
                  <dt>Published by</dt>
                  <dd>{newMeta.publisher ?? "Not published"}</dd>
                </div>
                <div>
                  <dt>Published</dt>
                  <dd>{when(newMeta.published_at)}</dd>
                </div>
                <div>
                  <dt>Based on</dt>
                  <dd>{newMeta.based_on ? `v${newMeta.based_on}` : "None"}</dd>
                </div>
                <div>
                  <dt>Hash</dt>
                  <dd className="mono" title={newMeta.sha256}>
                    {newMeta.sha256.slice(0, 6)}…{newMeta.sha256.slice(-4)}
                  </dd>
                </div>
              </dl>
            </section>
          ) : null}
        </div>
      </div>
    </>
  );
}

function VersionSelect({
  label,
  value,
  recipe,
  onPick,
}: {
  label: string;
  value: number;
  recipe: Recipe;
  onPick: (version: string) => void;
}) {
  return (
    <label className="sel">
      <span className="visually-hidden">{label}</span>
      <select
        value={value}
        onChange={(event) => {
          onPick(event.target.value);
        }}
      >
        {recipe.versions.map((v) => (
          <option key={v.version} value={v.version}>
            v{v.version} · {when(v.published_at ?? v.created_at)}
          </option>
        ))}
      </select>
    </label>
  );
}

function ChangeRow({
  change,
  names,
  pairs,
}: {
  change: FieldChange;
  names: Record<string, string>;
  pairs: Record<string, string>;
}) {
  const item = /^(ingredients|steps)\[(\d+)\]$/.exec(change.field);
  let label: string;
  let oldText: string;
  let newText: string;
  if (item?.[1] === "ingredients") {
    const read = (value: unknown) => {
      if (!value) return "";
      const line = ingredientLine(value as Ingredient, names);
      return line.measure ? `${line.name}, ${line.measure}` : line.name;
    };
    const known = (change.new ?? change.old) as Ingredient | null;
    label = `Ingredient · ${known ? (names[known.id] ?? words(known.id)) : Number(item[2]) + 1}`;
    oldText = read(change.old);
    newText = read(change.new);
  } else if (item?.[1] === "steps") {
    label = `Step ${Number(item[2]) + 1}`;
    oldText = typeof change.old === "string" ? change.old : "";
    newText = typeof change.new === "string" ? change.new : "";
  } else {
    label = LABEL[change.field] ?? words(change.field);
    oldText = show(change.field, change.old, pairs);
    newText = show(change.field, change.new, pairs);
  }
  const pieces = wordDiff(oldText, newText);
  return (
    <div className="dr">
      <div className="f">{label}</div>
      <div className={oldText ? "old" : "old none"}>
        {oldText ? <Pieces pieces={pieces.old} /> : "Not there"}
      </div>
      <div className={newText ? "new" : "new none"}>
        {newText ? <Pieces pieces={pieces.new} /> : "Removed"}
      </div>
    </div>
  );
}

function Pieces({ pieces }: { pieces: Piece[] }) {
  return (
    <>
      {pieces.map((piece, index) =>
        piece.kind === "removed" ? (
          <del key={index}>{piece.text}</del>
        ) : piece.kind === "added" ? (
          <ins key={index}>{piece.text}</ins>
        ) : (
          <Fragment key={index}>{piece.text}</Fragment>
        ),
      )}
    </>
  );
}

function show(field: string, value: unknown, pairs: Record<string, string>): string {
  if (value === null || value === undefined) return "";
  if (field === "image" && typeof value === "object") {
    const image = value as { version?: string; alt?: string };
    return `Photo v. ${image.version?.slice(0, 6) ?? ""}: ${image.alt ?? ""}`;
  }
  if (typeof value === "number")
    return field.endsWith("_minutes") ? `${value} m` : String(value);
  if (Array.isArray(value)) {
    return value
      .map((entry) =>
        field === "pairs_with" ? (pairs[String(entry)] ?? String(entry)) : String(entry),
      )
      .map((entry) =>
        field === "also_known_as" || field === "pairs_with" ? entry : words(entry),
      )
      .join(", ");
  }
  if (typeof value === "string" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

function Safety({
  data,
}: {
  data: { looser: string[]; stricter: string[]; notes: string[] } | null;
}) {
  if (!data) {
    return (
      <p className="problem" role="alert">
        One of these versions no longer reads against today’s catalog, so its food rules
        can’t be compared.
      </p>
    );
  }
  if (!data.looser.length && !data.stricter.length) {
    return (
      <div className="ok">
        <span aria-hidden="true">✓</span>
        <div>
          <b>No answer changes.</b> Diet, allergens, gluten-free, Jain, halal and onion or
          garlic give the same answers for both versions.
        </div>
      </div>
    );
  }
  return (
    <>
      {data.looser.length ? (
        <div className="looser">
          <b>Looser: shown to more people with a food rule.</b> A reviewer must confirm
          each line before publishing.
          <ul>
            {data.looser.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {data.stricter.length ? (
        <div className="stricter">
          <b>Stricter</b>
          <ul>
            {data.stricter.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {data.notes.length ? (
        <ul className="notes">
          {data.notes.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : null}
    </>
  );
}

function AnswerPairs({ old, now }: { old: Answers; now: Answers }) {
  const allergens = (a: Answers) => a.allergens.map(allergenName).join(", ") || "None";
  const yes = (value: boolean) => (value ? "Yes" : "No");
  const rows: [string, string, string][] = [
    ["Diet", DIET[old.diet] ?? old.diet, DIET[now.diet] ?? now.diet],
    ["Allergens", allergens(old), allergens(now)],
    ["Jain", yes(old.jain), yes(now.jain)],
    ["Halal", yes(old.halal), yes(now.halal)],
    ["Gluten-free", yes(old.gluten_free), yes(now.gluten_free)],
  ];
  return (
    <dl className="pairs">
      {rows.map(([label, a, b]) => (
        <div className="sr" key={label}>
          <dt>{label}</dt>
          <dd className={a === b ? "chip ghost" : "chip warn"}>
            {a === b ? `${a} = ${b}` : `${a} → ${b}`}
          </dd>
        </div>
      ))}
    </dl>
  );
}
