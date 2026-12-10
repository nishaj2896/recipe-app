// Edit a recipe as a draft (approved mockup "editor"). Nothing here
// publishes: a draft is saved to the database and checked as you type; it
// reaches the app only through a changeset, from phase 3a.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { COURSES, keysOf, MOODS } from "../../src/rules/labels";
import { api } from "./api";
import { BothChanged, CarriedNotice, StaleNotice } from "./Carry";
import { bothChangedSteps, outOfDate } from "./carryModel";
import { amountText, changesOf, matchIngredients, parseAmount } from "./editModel";
import { Failure } from "./Failure";
import {
  allergenName,
  cuisineName,
  CUISINE_SLUGS,
  DIET,
  photoUrl,
  when,
  words,
} from "./format";
import { StatusChip } from "./StatusChip";
import type {
  Answers,
  CatalogItem,
  Draft,
  Ingredient,
  Preview,
  Recipe,
  RecipeDocument,
} from "./types";

const COURSE_SLUGS = keysOf(COURSES);
const MOOD_SLUGS = keysOf(MOODS);
const PREVIEW_DELAY_MS = 600;

export function Editor() {
  const { id = "" } = useParams();
  const recipe = useQuery({
    queryKey: ["recipe", id, "published"],
    queryFn: () => api.recipe(id),
  });
  const draft = useQuery({ queryKey: ["draft", id], queryFn: () => api.draft(id) });
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });

  if (recipe.isPending || draft.isPending) return <p className="empty">Loading…</p>;
  if (recipe.isError || draft.isError) {
    return (
      <p className="empty" role="alert">
        The recipe didn’t load. Reload the page to try again.
      </p>
    );
  }
  if (me.data && !me.data.can_edit) {
    return (
      <p className="empty" role="alert">
        Your role can read recipes but not edit them.
      </p>
    );
  }
  if (!draft.data) return <NoDraft recipe={recipe.data} />;
  // Keyed by version: a new draft starts a fresh form.
  return <DraftForm key={draft.data.version} recipe={recipe.data} draft={draft.data} />;
}

function NoDraft({ recipe }: { recipe: Recipe }) {
  const client = useQueryClient();
  const start = useMutation({
    mutationFn: () => api.startDraft(recipe.id),
    onSuccess: () => client.invalidateQueries({ queryKey: ["draft", recipe.id] }),
  });
  return (
    <>
      <Crumb recipe={recipe} />
      <div className="card startdraft">
        <h2>No draft yet</h2>
        <p>
          A draft starts as a copy of published v{recipe.published_version}. The app keeps
          showing v{recipe.published_version} until a changeset is published.
        </p>
        <button
          type="button"
          className="btn primary"
          onClick={() => {
            start.mutate();
          }}
          disabled={start.isPending}
        >
          Start a draft
        </button>
        <Failure error={start.error} />
      </div>
    </>
  );
}

function Crumb({ recipe }: { recipe: Recipe }) {
  return (
    <nav className="crumb" aria-label="Breadcrumb">
      <Link to="/">Recipes</Link> / {cuisineName(recipe.document.cuisine)} /{" "}
      <Link to={`/recipes/${recipe.id}`}>{recipe.document.name}</Link> / Edit
    </nav>
  );
}

function DraftForm({ recipe, draft }: { recipe: Recipe; draft: Draft }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const catalog = useQuery({
    queryKey: ["ingredients"],
    queryFn: api.ingredients,
    staleTime: 10 * 60_000,
  });
  const [doc, setDoc] = useState<RecipeDocument>(() => structuredClone(draft.document));
  const [saved, setSaved] = useState(() => JSON.stringify(draft.document));
  const [savedAt, setSavedAt] = useState<string>(draft.created_at);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const dirty = JSON.stringify(doc) !== saved;
  const published = recipe.document;

  const byId = useMemo(
    () => new Map((catalog.data?.ingredients ?? []).map((item) => [item.id, item])),
    [catalog.data],
  );
  const names = useMemo(() => {
    const found: Record<string, string> = { ...recipe.ingredient_names };
    for (const [key, item] of byId) found[key] = item.name;
    return found;
  }, [byId, recipe.ingredient_names]);

  const checked = useDebounced(doc, PREVIEW_DELAY_MS);
  const preview = useQuery({
    queryKey: ["preview", recipe.id, JSON.stringify(checked)],
    queryFn: () => api.preview(recipe.id, checked),
    placeholderData: (previous) => previous,
    staleTime: Infinity,
  });

  const save = useMutation({
    mutationFn: () => api.saveDraft(recipe.id, draft.version, doc),
    onSuccess: () => {
      setSaved(JSON.stringify(doc));
      setSavedAt(new Date().toISOString());
      void client.invalidateQueries({ queryKey: ["changeset"] });
    },
  });
  const discard = useMutation({
    mutationFn: () => api.discardDraft(recipe.id, draft.version),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["draft", recipe.id] });
      void client.invalidateQueries({ queryKey: ["changesets"] });
      void navigate(`/recipes/${recipe.id}`);
    },
  });

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty]);

  const set = <K extends keyof RecipeDocument>(key: K, value: RecipeDocument[K]) => {
    setDoc((current) => ({ ...current, [key]: value }));
  };
  const ingredients = doc.ingredients ?? [];
  const steps = doc.steps ?? [];
  const setIngredient = (index: number, item: Ingredient) => {
    set(
      "ingredients",
      ingredients.map((old, i) => (i === index ? item : old)),
    );
  };
  const changes = changesOf(published, doc, names);
  const photo = photoUrl(recipe.id, doc.image?.version);
  const frozen = draft.status !== "draft";
  const stale = !frozen && outOfDate(draft);
  const bothSteps = bothChangedSteps(draft);

  return (
    <>
      <Crumb recipe={recipe} />
      <header className="head">
        <div className="hero">
          {photo ? (
            <img className="photo" src={photo} alt={doc.image?.alt ?? ""} />
          ) : (
            <span className="photo none" aria-hidden="true" />
          )}
          <div>
            <h1>{doc.name || published.name}</h1>
            <p className="sub">
              Draft v{draft.version}, based on published v{draft.based_on} ·{" "}
              {dirty ? "unsaved changes" : `saved ${when(savedAt)}`}
              {draft.changeset_id ? (
                <>
                  {" "}
                  · in{" "}
                  <Link className="accent" to={`/changesets/${draft.changeset_id}`}>
                    a changeset
                  </Link>
                </>
              ) : null}
            </p>
          </div>
        </div>
        <div className="actions">
          {stale ? (
            <span className="chip warn">● Out of date</span>
          ) : (
            <StatusChip status={draft.status} version={draft.version} />
          )}
          {confirmDiscard ? (
            <>
              <button
                type="button"
                className="btn danger"
                onClick={() => {
                  discard.mutate();
                }}
                disabled={discard.isPending}
              >
                Discard v{draft.version} for good
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setConfirmDiscard(false);
                }}
              >
                Keep it
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn quiet"
              onClick={() => {
                setConfirmDiscard(true);
              }}
              disabled={frozen}
            >
              Discard draft
            </button>
          )}
          <Link
            className="btn"
            to={`/recipes/${recipe.id}/compare?from=${draft.based_on}&to=${draft.version}`}
          >
            Compare with v{draft.based_on}
          </Link>
          <button
            type="button"
            className="btn primary"
            onClick={() => {
              save.mutate();
            }}
            disabled={!dirty || save.isPending || frozen}
          >
            {save.isPending ? "Saving…" : "Save draft"}
          </button>
        </div>
      </header>
      <Failure error={save.error ?? discard.error} />
      {stale ? (
        <StaleNotice
          recipeId={recipe.id}
          name={published.name}
          draft={draft}
          dirty={dirty}
        />
      ) : (
        <CarriedNotice draft={draft} />
      )}
      {frozen ? (
        <p className="note" role="note">
          This draft is in review, so it can’t change. Withdraw its changeset to edit it
          again.
        </p>
      ) : null}

      <div className="grid edit">
        <form
          className="card doc form"
          aria-label="Draft"
          onSubmit={(event) => {
            event.preventDefault();
            if (dirty && !frozen) save.mutate();
          }}
        >
          <fieldset disabled={frozen}>
            <div className="row5">
              <Field label="Name" wide>
                <input
                  value={doc.name}
                  onChange={(e) => {
                    set("name", e.target.value);
                  }}
                  maxLength={120}
                />
              </Field>
              <Field label="Cuisine">
                <select
                  value={doc.cuisine ?? ""}
                  onChange={(e) => {
                    set("cuisine", e.target.value);
                  }}
                >
                  {CUISINE_SLUGS.map((slug) => (
                    <option key={slug} value={slug}>
                      {cuisineName(slug)}
                    </option>
                  ))}
                </select>
              </Field>
              <NumberField
                label="Serves"
                value={doc.serves}
                was={published.serves}
                onChange={(v) => {
                  set("serves", v);
                }}
              />
              <NumberField
                label="Prep (m)"
                value={doc.prep_minutes}
                was={published.prep_minutes}
                onChange={(v) => {
                  set("prep_minutes", v);
                }}
              />
              <NumberField
                label="Cook (m)"
                value={doc.cook_minutes}
                was={published.cook_minutes}
                onChange={(v) => {
                  set("cook_minutes", v);
                }}
              />
            </div>

            <div className="row2">
              <Toggles
                label="Course"
                options={COURSE_SLUGS}
                names={COURSES}
                chosen={doc.courses ?? []}
                onChange={(v) => {
                  set("courses", v);
                }}
              />
              <Toggles
                label="Mood"
                options={MOOD_SLUGS}
                names={MOODS}
                chosen={doc.moods ?? []}
                onChange={(v) => {
                  set("moods", v);
                }}
              />
            </div>

            <h3>Ingredients</h3>
            <table className="ingtable">
              <thead>
                <tr>
                  <th scope="col">
                    <span className="visually-hidden">Move</span>
                  </th>
                  <th scope="col">Ingredient</th>
                  <th scope="col">Amount</th>
                  <th scope="col">Unit</th>
                  <th scope="col">Note</th>
                  <th scope="col">
                    <span className="visually-hidden">Remove</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {ingredients.map((item, index) => (
                  <IngredientRow
                    key={`${item.id}-${index}`}
                    item={item}
                    was={published.ingredients?.find((old) => old.id === item.id)}
                    name={names[item.id] ?? words(item.id)}
                    units={unitsFor(byId.get(item.id), catalog.data?.units, item.unit)}
                    first={index === 0}
                    last={index === ingredients.length - 1}
                    onChange={(next) => {
                      setIngredient(index, next);
                    }}
                    onMove={(by) => {
                      set("ingredients", moved(ingredients, index, by));
                    }}
                    onRemove={() => {
                      set(
                        "ingredients",
                        ingredients.filter((_, i) => i !== index),
                      );
                    }}
                  />
                ))}
              </tbody>
            </table>
            <IngredientPicker
              catalog={catalog.data?.ingredients ?? []}
              used={new Set(ingredients.map((i) => i.id))}
              onPick={(item) => {
                set("ingredients", [
                  ...ingredients,
                  {
                    id: item.id,
                    amount: 1,
                    ...(item.units[0] ? { unit: item.units[0] } : {}),
                  },
                ]);
              }}
            />

            <h3>Steps</h3>
            <ol className="editsteps">
              {steps.map((step, index) => {
                const changed = published.steps?.[index] !== step;
                const theirs = published.steps?.[index];
                const both =
                  bothSteps.has(index + 1) &&
                  !stale &&
                  theirs !== undefined &&
                  theirs !== step;
                return (
                  <Fragment key={index}>
                    <li>
                      <span className="num" aria-hidden="true">
                        {index + 1}
                      </span>
                      <textarea
                        aria-label={`Step ${index + 1}`}
                        className={changed ? "changed" : undefined}
                        value={step}
                        rows={Math.max(2, Math.ceil(step.length / 90))}
                        onChange={(e) => {
                          set(
                            "steps",
                            steps.map((old, i) => (i === index ? e.target.value : old)),
                          );
                        }}
                      />
                      <span className="rowtools">
                        <button
                          type="button"
                          className="icon"
                          aria-label={`Move step ${index + 1} up`}
                          disabled={index === 0}
                          onClick={() => {
                            set("steps", moved(steps, index, -1));
                          }}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          className="icon"
                          aria-label={`Move step ${index + 1} down`}
                          disabled={index === steps.length - 1}
                          onClick={() => {
                            set("steps", moved(steps, index, 1));
                          }}
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          className="icon"
                          aria-label={`Remove step ${index + 1}`}
                          onClick={() => {
                            set(
                              "steps",
                              steps.filter((_, i) => i !== index),
                            );
                          }}
                        >
                          ×
                        </button>
                      </span>
                    </li>
                    {both ? (
                      <li className="stepnote-row">
                        <BothChanged
                          version={draft.based_on}
                          theirs={theirs}
                          onUse={() => {
                            set(
                              "steps",
                              steps.map((old, i) => (i === index ? theirs : old)),
                            );
                          }}
                        />
                      </li>
                    ) : null}
                  </Fragment>
                );
              })}
            </ol>
            <button
              type="button"
              className="add"
              onClick={() => {
                set("steps", [...steps, ""]);
              }}
            >
              + Add step
            </button>

            <Pairs
              pairs={(doc.pairs_with as string[] | undefined) ?? []}
              names={recipe.pair_names}
              self={recipe.id}
              onChange={(v) => {
                set("pairs_with", v);
              }}
            />
          </fieldset>
        </form>

        <div className="side-col">
          <ChecksBox
            preview={preview.data}
            loading={preview.isFetching}
            error={preview.error}
          />
          <RulesBox
            answers={preview.data?.answers ?? null}
            published={recipe.answers}
            preview={preview.data}
            version={draft.based_on}
          />
          <section className="card box" aria-label="Your changes">
            <h2>Your changes</h2>
            {changes.length ? (
              <ul className="changes">
                {changes.map((change, index) => (
                  <li key={index}>
                    <span className={`sign ${change.kind}`} aria-label={change.kind}>
                      {change.kind === "added"
                        ? "+"
                        : change.kind === "removed"
                          ? "−"
                          : "~"}
                    </span>
                    {change.text}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="sub">Same as published v{draft.based_on} so far.</p>
            )}
          </section>
          <ChangesetBox draft={draft} dirty={dirty} />
        </div>
      </div>
    </>
  );
}

function useDebounced<T>(value: T, delay: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSettled(value);
    }, delay);
    return () => {
      window.clearTimeout(timer);
    };
  }, [value, delay]);
  return settled;
}

function without(item: Ingredient, ...keys: (keyof Ingredient)[]): Ingredient {
  return Object.fromEntries(
    Object.entries(item).filter(([key]) => !keys.includes(key as keyof Ingredient)),
  ) as unknown as Ingredient;
}

function moved<T>(list: T[], index: number, by: number): T[] {
  const next = [...list];
  const [item] = next.splice(index, 1);
  if (item === undefined) return list;
  next.splice(index + by, 0, item);
  return next;
}

function unitsFor(
  item: CatalogItem | undefined,
  every: string[] | undefined,
  current: string | undefined,
): string[] {
  const known = item?.units.length ? item.units : (every ?? []);
  return current && !known.includes(current) ? [current, ...known] : known;
}

function Field({
  label,
  wide,
  children,
}: {
  label: string;
  wide?: boolean;
  children: React.ReactNode;
}) {
  return (
    <label className={wide ? "field wide" : "field"}>
      <span>{label}</span>
      {children}
    </label>
  );
}

function NumberField({
  label,
  value,
  was,
  onChange,
}: {
  label: string;
  value: number | undefined;
  was: number | undefined;
  onChange: (value: number | undefined) => void;
}) {
  return (
    <Field label={label}>
      <input
        inputMode="numeric"
        className={value !== was ? "changed" : undefined}
        value={value ?? ""}
        onChange={(e) => {
          const typed = e.target.value.replace(/\D/g, "");
          onChange(typed ? Number(typed) : undefined);
        }}
      />
    </Field>
  );
}

function Toggles({
  label,
  options,
  names,
  chosen,
  onChange,
}: {
  label: string;
  options: readonly string[];
  names: Record<string, string>;
  chosen: string[];
  onChange: (value: string[]) => void;
}) {
  return (
    <div className="toggles" role="group" aria-label={label}>
      <span className="label">{label}</span>
      <div>
        {options.map((slug) => {
          const on = chosen.includes(slug);
          return (
            <button
              key={slug}
              type="button"
              className={on ? "pill on" : "pill"}
              aria-pressed={on}
              onClick={() => {
                onChange(on ? chosen.filter((c) => c !== slug) : [...chosen, slug]);
              }}
            >
              {names[slug] ?? words(slug)}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function IngredientRow({
  item,
  was,
  name,
  units,
  first,
  last,
  onChange,
  onMove,
  onRemove,
}: {
  item: Ingredient;
  was: Ingredient | undefined;
  name: string;
  units: string[];
  first: boolean;
  last: boolean;
  onChange: (item: Ingredient) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
}) {
  const [typed, setTyped] = useState(amountText(item));
  const parsed = parseAmount(typed);
  const oldText = was ? amountText(was) : "";
  const changed = !was || oldText !== amountText(item) || was.unit !== item.unit;
  return (
    <tr className={changed ? "changed" : undefined}>
      <td className="rowtools">
        <button
          type="button"
          className="icon"
          aria-label={`Move ${name} up`}
          disabled={first}
          onClick={() => {
            onMove(-1);
          }}
        >
          ↑
        </button>
        <button
          type="button"
          className="icon"
          aria-label={`Move ${name} down`}
          disabled={last}
          onClick={() => {
            onMove(1);
          }}
        >
          ↓
        </button>
      </td>
      <td className="iname">{name}</td>
      <td>
        <input
          aria-label={`${name} amount`}
          aria-invalid={parsed === null}
          className={was && oldText !== amountText(item) ? "changed" : undefined}
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value);
            const value = parseAmount(e.target.value);
            if (value === null) return;
            const rest = without(item, "amount", "to_taste");
            onChange(
              value === "to taste"
                ? { ...rest, to_taste: true }
                : value === undefined
                  ? rest
                  : {
                      ...rest,
                      amount: value,
                      ...(item.to_taste ? { to_taste: true } : {}),
                    },
            );
          }}
        />
        {was && oldText !== amountText(item) ? (
          <small className="was">was {oldText || "none"}</small>
        ) : null}
        {parsed === null ? <small className="bad">Not an amount</small> : null}
      </td>
      <td>
        <select
          aria-label={`${name} unit`}
          value={item.unit ?? ""}
          onChange={(e) => {
            const rest = without(item, "unit");
            onChange(e.target.value ? { ...rest, unit: e.target.value } : rest);
          }}
        >
          <option value="">—</option>
          {units.map((unit) => (
            <option key={unit} value={unit}>
              {unit}
            </option>
          ))}
        </select>
      </td>
      <td>
        <input
          aria-label={`${name} note`}
          className="note-in"
          placeholder="add a note"
          value={item.note ?? ""}
          maxLength={120}
          onChange={(e) => {
            const rest = without(item, "note");
            onChange(e.target.value ? { ...rest, note: e.target.value } : rest);
          }}
        />
      </td>
      <td>
        <button
          type="button"
          className="icon"
          aria-label={`Remove ${name}`}
          onClick={onRemove}
        >
          ×
        </button>
      </td>
    </tr>
  );
}

function IngredientPicker({
  catalog,
  used,
  onPick,
}: {
  catalog: CatalogItem[];
  used: Set<string>;
  onPick: (item: CatalogItem) => void;
}) {
  const [typed, setTyped] = useState("");
  const [active, setActive] = useState(0);
  const list = useId();
  const input = useRef<HTMLInputElement>(null);
  const found = matchIngredients(catalog, typed, used);
  const pick = (item: CatalogItem) => {
    onPick(item);
    setTyped("");
    setActive(0);
    input.current?.focus();
  };
  return (
    <div className="picker">
      <input
        ref={input}
        role="combobox"
        aria-label="Add an ingredient"
        aria-expanded={found.length > 0}
        aria-controls={list}
        aria-activedescendant={found[active] ? `${list}-${active}` : undefined}
        placeholder="+ Add an ingredient from the catalog"
        value={typed}
        onChange={(e) => {
          setTyped(e.target.value);
          setActive(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((a) => Math.min(a + 1, found.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter") {
            e.preventDefault();
            const item = found[active];
            if (item) pick(item);
          } else if (e.key === "Escape") {
            setTyped("");
          }
        }}
      />
      {typed.trim().length >= 2 ? (
        <ul className="suggest" id={list} role="listbox" aria-label="Catalog ingredients">
          {found.map((item, index) => (
            <li
              key={item.id}
              id={`${list}-${index}`}
              role="option"
              aria-selected={index === active}
              className={index === active ? "on" : undefined}
              onMouseDown={(e) => {
                e.preventDefault();
                pick(item);
              }}
            >
              <div>
                <b>{item.name}</b>
                <small>{[item.id, ...item.units.slice(0, 3)].join(" · ")}</small>
              </div>
              <span className="tags">
                {item.diet === "vegan" ? <span className="tag go">Vegan</span> : null}
                {item.jain ? <span className="tag go">Jain</span> : null}
                {item.allergens.map((a) => (
                  <span key={a} className="tag stop">
                    {allergenName(a)}
                  </span>
                ))}
              </span>
            </li>
          ))}
          {found.length === 0 ? (
            <li className="none">Nothing in the catalog matches.</li>
          ) : null}
          <li className="hint" aria-hidden="true">
            Only catalog ingredients can be picked. A new ingredient needs an ingredient
            changeset (phase 3b).
          </li>
        </ul>
      ) : null}
    </div>
  );
}

function Pairs({
  pairs,
  names,
  self,
  onChange,
}: {
  pairs: string[];
  names: Record<string, string>;
  self: string;
  onChange: (pairs: string[]) => void;
}) {
  const [typed, setTyped] = useState("");
  const [known, setKnown] = useState(names);
  const q = useDebounced(typed.trim(), 300);
  const found = useQuery({
    queryKey: ["recipes", q, "", 0],
    queryFn: () => api.recipes(q, "", 0),
    enabled: q.length >= 2,
  });
  const choices = (found.data?.recipes ?? [])
    .filter((r) => r.id !== self && !pairs.includes(r.id))
    .slice(0, 6);
  return (
    <>
      <h3>Pairs well with</h3>
      <div className="pairs">
        {pairs.map((pair) => (
          <span key={pair} className="pill on soft">
            {known[pair] ?? pair}
            <button
              type="button"
              className="x"
              aria-label={`Remove ${known[pair] ?? pair}`}
              onClick={() => {
                onChange(pairs.filter((p) => p !== pair));
              }}
            >
              ×
            </button>
          </span>
        ))}
        <span className="picker small">
          <input
            aria-label="Add a pairing"
            placeholder="+ Add"
            value={typed}
            onChange={(e) => {
              setTyped(e.target.value);
            }}
          />
          {choices.length && typed.trim().length >= 2 ? (
            <ul className="suggest" role="listbox" aria-label="Recipes">
              {choices.map((r) => (
                <li
                  key={r.id}
                  role="option"
                  aria-selected={false}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    setKnown((k) => ({ ...k, [r.id]: r.name }));
                    onChange([...pairs, r.id]);
                    setTyped("");
                  }}
                >
                  <div>
                    <b>{r.name}</b>
                    <small>{cuisineName(r.cuisine)}</small>
                  </div>
                </li>
              ))}
            </ul>
          ) : null}
        </span>
      </div>
    </>
  );
}

function ChecksBox({
  preview,
  loading,
  error,
}: {
  preview: Preview | undefined;
  loading: boolean;
  error: Error | null;
}) {
  return (
    <section className="card box" aria-label="Checks as you type" aria-busy={loading}>
      <h2>Checks as you type</h2>
      {error ? (
        <p className="problem" role="alert">
          The checks didn’t run: {error.message}
        </p>
      ) : !preview ? (
        <p className="sub">Checking…</p>
      ) : (
        <ul className="checks">
          {preview.load_error ? (
            <CheckLine ok={false} title="Doesn’t read cleanly">
              {preview.load_error}
            </CheckLine>
          ) : (
            <CheckLine ok title="Reads cleanly">
              Every ingredient is in the catalog; amounts and units are valid.
            </CheckLine>
          )}
          {preview.problems.map((problem, index) => (
            <CheckLine key={index} ok={false} title={problem.message}>
              Rule: {words(problem.rule)}. Changesets can’t be submitted with this.
            </CheckLine>
          ))}
          {!preview.load_error && preview.problems.length === 0 ? (
            <CheckLine ok title="Content rules pass">
              Amounts per serving, times, steps and every ingredient used.
            </CheckLine>
          ) : null}
        </ul>
      )}
    </section>
  );
}

function CheckLine({
  ok,
  title,
  children,
}: {
  ok: boolean;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <li className={ok ? "check ok" : "check bad"}>
      <span className="mark" aria-hidden="true">
        {ok ? "✓" : "!"}
      </span>
      <div>
        <b>{title}</b>
        <small>{children}</small>
      </div>
    </li>
  );
}

function RulesBox({
  answers,
  published,
  preview,
  version,
}: {
  answers: Answers | null;
  published: Answers | null;
  preview: Preview | undefined;
  version: number;
}) {
  const shown = answers ?? published;
  const moved =
    (preview?.looser.length ?? 0) +
    (preview?.stricter.length ?? 0) +
    (preview?.notes.length ?? 0);
  const differs = (key: keyof Answers) =>
    answers &&
    published &&
    JSON.stringify(answers[key]) !== JSON.stringify(published[key]);
  const rules: [keyof Answers, string, string][] = shown
    ? [
        ["diet", "Diet", DIET[shown.diet] ?? shown.diet],
        [
          "allergens",
          "Allergens",
          shown.allergens.map(allergenName).join(", ") || "None",
        ],
        ["gluten_free", "Gluten-free", shown.gluten_free ? "Yes" : "No"],
        ["jain", "Jain", shown.jain ? "Yes" : "No"],
        ["halal", "Halal", shown.halal ? "Yes" : "No"],
        ["onion_garlic", "Onion or garlic", shown.onion_garlic ? "Has it" : "None"],
        ["iron_rich", "Iron-rich", shown.iron_rich ? "Yes" : "No"],
        ["badges", "Badges", shown.badges.map(words).join(", ") || "None"],
      ]
    : [];
  return (
    <section className="card box" aria-label="Food rules if published">
      <h2>Food rules if published</h2>
      {preview && !moved ? (
        <p className="sub">Same as published v{version}. Nothing would move.</p>
      ) : null}
      {preview?.looser.length ? (
        <div className="looser">
          <b>Looser: a reviewer must confirm each</b>
          <ul>
            {preview.looser.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {preview?.stricter.length ? (
        <div className="stricter">
          <b>Stricter</b>
          <ul>
            {preview.stricter.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {preview?.notes.length ? (
        <ul className="notes">
          {preview.notes.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : null}
      <dl className="rules two">
        {rules.map(([key, label, value]) => (
          <div className={differs(key) ? "rule moved" : "rule"} key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function ChangesetBox({ draft, dirty }: { draft: Draft; dirty: boolean }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const open = useQuery({
    queryKey: ["changesets", "open"],
    queryFn: () => api.changesets("open"),
  });
  const [choice, setChoice] = useState("");
  const [title, setTitle] = useState("");
  const add = useMutation({
    mutationFn: async () => {
      const target = choice === "new" ? (await api.openChangeset(title)).id : choice;
      await api.addRecipe(target, draft.recipe_id);
      return target;
    },
    onSuccess: async (target) => {
      await client.invalidateQueries({ queryKey: ["draft", draft.recipe_id] });
      void client.invalidateQueries({ queryKey: ["changesets"] });
      void navigate(`/changesets/${target}`);
    },
  });

  if (draft.changeset_id) {
    return (
      <section className="card box" aria-label="Changeset">
        <h2>Changeset</h2>
        <p className="sub">
          This draft is in a changeset.{" "}
          <Link className="accent" to={`/changesets/${draft.changeset_id}`}>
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
          disabled={!ready || add.isPending}
          onClick={() => {
            add.mutate();
          }}
        >
          Add to changeset
        </button>
        {dirty ? <small className="sub">Save the draft first.</small> : null}
        <Failure error={add.error} />
      </div>
    </section>
  );
}
