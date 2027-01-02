// Edit an ingredient as a draft (approved mockup "ingredient editor"). A
// draft is saved to the database and checked as you type: the side panel
// shows what it does to every recipe that uses the ingredient. It reaches
// the app only through a changeset, once the catalog publishes from here.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api } from "./api";
import { ChangesetBox } from "./ChangesetBox";
import { Failure } from "./Failure";
import { ALLERGEN_SLUGS, allergenName, ingredientPhotoUrl, when, words } from "./format";
import { useDebounced } from "./hooks";
import {
  addedTerms,
  badgeMoves,
  documentChanges,
  fold,
  NUMBERS,
  ownNutrients,
  plural,
  range,
  rangeText,
  STATES,
  UNITS,
  withNutrients,
  withWeights,
} from "./ingredientModel";
import { StatusChip } from "./StatusChip";
import type {
  CatalogEntry,
  IngredientDocument,
  IngredientDraft,
  IngredientFields,
  IngredientImpact,
  NutrientEntry,
  WeightEntry,
} from "./types";

const PREVIEW_DELAY_MS = 600;
// Salt or onion reach over a thousand recipes: their panel waits longer.
const BUSY_PREVIEW_DELAY_MS = 1500;
const BUSY = 300;

const CLASSES = [
  ["A", "A · main"],
  ["B", "B · supporting"],
  ["S", "S · staple"],
] as const;

const DIETS = [
  ["vegan", "Vegan"],
  ["vegetarian", "Vegetarian"],
  ["egg", "Egg"],
  ["non_veg", "Non-veg"],
] as const;

export function IngredientEditor() {
  const { id = "" } = useParams();
  const entry = useQuery({
    queryKey: ["catalog", id],
    queryFn: () => api.catalogEntry(id),
  });
  const draft = useQuery({
    queryKey: ["ingredient-draft", id],
    queryFn: () => api.ingredientDraft(id),
  });
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });

  if (entry.isPending || draft.isPending) return <p className="empty">Loading…</p>;
  if (entry.isError || draft.isError) {
    return (
      <p className="empty" role="alert">
        The ingredient didn’t load. Reload the page to try again.
      </p>
    );
  }
  const canEdit = me.data?.can_edit ?? false;
  // Keyed by version: a new draft starts a fresh form.
  return (
    <IngredientForm
      key={draft.data?.version ?? "published"}
      entry={entry.data}
      draft={draft.data}
      canEdit={canEdit}
    />
  );
}

function IngredientForm({
  entry,
  draft,
  canEdit,
}: {
  entry: CatalogEntry;
  draft: IngredientDraft | null;
  canEdit: boolean;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const id = entry.row.id;
  const published = entry.document;
  const [doc, setDoc] = useState<IngredientDocument>(() =>
    structuredClone(draft?.document ?? published),
  );
  const [saved, setSaved] = useState(() => JSON.stringify(draft?.document ?? published));
  const [savedAt, setSavedAt] = useState(draft?.created_at ?? null);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [comparing, setComparing] = useState(false);
  const dirty = JSON.stringify(doc) !== saved;
  const locked = !draft || draft.status !== "draft" || !canEdit;

  const refresh = async () => {
    await client.invalidateQueries({ queryKey: ["ingredient-draft", id] });
    void client.invalidateQueries({ queryKey: ["catalog"], exact: true });
  };
  const start = useMutation({
    mutationFn: () => api.startIngredientDraft(id),
    onSuccess: refresh,
  });
  const save = useMutation({
    mutationFn: (version: number) => api.saveIngredientDraft(id, version, doc),
    onSuccess: () => {
      setSaved(JSON.stringify(doc));
      setSavedAt(new Date().toISOString());
      void client.invalidateQueries({ queryKey: ["changeset"] });
    },
  });
  const discard = useMutation({
    mutationFn: (version: number) => api.discardIngredientDraft(id, version),
    onSuccess: async () => {
      await refresh();
      void client.invalidateQueries({ queryKey: ["changesets"] });
      void navigate("/ingredients");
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

  const checked = useDebounced(
    doc,
    entry.row.used_in > BUSY ? BUSY_PREVIEW_DELAY_MS : PREVIEW_DELAY_MS,
  );
  const preview = useQuery({
    queryKey: ["ingredient-preview", id, JSON.stringify(checked)],
    queryFn: () => api.previewIngredient(id, checked),
    placeholderData: (previous) => previous,
    staleTime: Infinity,
    enabled: Boolean(draft),
  });

  const fields = doc.ingredient;
  const before = published.ingredient;
  const set = (change: Partial<IngredientFields>) => {
    setDoc((current) => ({
      ...current,
      ingredient: { ...current.ingredient, ...change },
    }));
  };
  const photo = ingredientPhotoUrl(id, fields.image?.version);
  const changes = documentChanges(published, doc);

  return (
    <>
      <nav className="crumb" aria-label="Breadcrumb">
        <Link to="/ingredients">Ingredients</Link> / {before.name}
      </nav>
      <header className="head">
        <div>
          <h1>{fields.name || before.name}</h1>
          <p className="sub">
            {draft ? (
              <>
                Draft v{draft.version} of published v{draft.based_on} ·{" "}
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
              </>
            ) : (
              <>
                Published v{entry.row.published_version} · {entry.row.category.name} ·
                used in {plural(entry.row.used_in, "recipe")}
              </>
            )}
          </p>
        </div>
        <div className="actions">
          {draft ? (
            <>
              <StatusChip status={draft.status} version={draft.version} />
              {confirmDiscard ? (
                <>
                  <button
                    type="button"
                    className="btn danger"
                    onClick={() => {
                      discard.mutate(draft.version);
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
                  disabled={locked}
                >
                  Discard draft
                </button>
              )}
              <button
                type="button"
                className="btn"
                aria-pressed={comparing}
                onClick={() => {
                  setComparing(!comparing);
                }}
              >
                Compare with v{draft.based_on}
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={locked || !dirty || save.isPending}
                onClick={() => {
                  save.mutate(draft.version);
                }}
              >
                Save draft
              </button>
            </>
          ) : canEdit ? (
            <button
              type="button"
              className="btn primary"
              onClick={() => {
                start.mutate();
              }}
              disabled={start.isPending || entry.row.retired}
            >
              Start a draft
            </button>
          ) : null}
        </div>
      </header>
      <Failure error={start.error ?? save.error ?? discard.error} />
      {!draft ? (
        <p className="note wide">
          {canEdit
            ? `This is published v${entry.row.published_version}. A draft starts as a copy of it; the app keeps showing v${entry.row.published_version} until a changeset is published.`
            : "Your role can read the catalog but not edit it."}
        </p>
      ) : null}
      {comparing && draft ? <Changes changes={changes} based={draft.based_on} /> : null}

      <div className="two catalog">
        <div>
          <section className="panel" aria-labelledby="identity">
            <h2 id="identity">Identity</h2>
            <p className="lede">
              The id is how recipes refer to the ingredient, so it can’t change once
              published.
            </p>
            <div className="g3">
              <label>
                <span className="fl">Name</span>
                <input
                  className={fields.name !== before.name ? "iv ch" : "iv"}
                  value={fields.name}
                  maxLength={80}
                  disabled={locked}
                  onChange={(e) => {
                    set({ name: e.target.value });
                  }}
                />
              </label>
              <label>
                <span className="fl">Id</span>
                <input className="iv ro" value={id} readOnly disabled />
              </label>
              <label>
                <span className="fl">Category</span>
                <select
                  className={fields.category !== before.category ? "iv ch" : "iv"}
                  value={fields.category}
                  disabled={locked}
                  onChange={(e) => {
                    set({ category: e.target.value });
                  }}
                >
                  {entry.categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="gap">
              <span className="fl" id="class-label">
                Pantry class
              </span>
              <Seg
                labelledBy="class-label"
                options={CLASSES}
                value={fields.class}
                was={before.class}
                disabled={locked}
                onChange={(value) => {
                  set({ class: value });
                }}
              />
              <p className="hint">
                A = the ingredient a dish is built around, B = supporting, S = a staple
                most kitchens have (salt, oil, spices). Matching and “missing items” on
                the card depend on this.
              </p>
            </div>
          </section>

          <section className="panel" aria-labelledby="rules">
            <h2 id="rules">Food rules</h2>
            <p className="lede">
              These decide who sees every recipe that uses {before.name.toLowerCase()}.
              Changing them shows up in the changeset’s food-safety check, recipe by
              recipe.
            </p>
            <div className="g2">
              <div>
                <span className="fl" id="diet-label">
                  Diet
                </span>
                <Seg
                  labelledBy="diet-label"
                  options={DIETS}
                  value={fields.diet}
                  was={before.diet}
                  disabled={locked}
                  onChange={(value) => {
                    set({ diet: value });
                  }}
                />
              </div>
              <div>
                <span className="fl" id="jain-label">
                  Jain
                </span>
                <Seg
                  labelledBy="jain-label"
                  options={[
                    ["yes", "Follows the rule"],
                    ["no", "Not Jain"],
                  ]}
                  value={fields.jain === false ? "no" : "yes"}
                  was={before.jain === false ? "no" : "yes"}
                  disabled={locked}
                  onChange={(value) => {
                    // The files leave jain out when it is true.
                    const next = { ...doc.ingredient };
                    if (value === "no") next.jain = false;
                    else delete next.jain;
                    setDoc({ ...doc, ingredient: next });
                  }}
                />
                <p className="hint">
                  The Jain rule: no roots, onion or garlic, yeast, sprouts, brinjal,
                  cauliflower, figs or fermented batter. Dairy is fine.
                </p>
              </div>
            </div>
            <div className="gap" role="group" aria-labelledby="allergen-label">
              <span className="fl" id="allergen-label">
                Allergens
              </span>
              <div className="pills">
                {ALLERGEN_SLUGS.map((slug) => {
                  const chosen = fields.allergens ?? [];
                  const on = chosen.includes(slug);
                  const moved = on !== (before.allergens ?? []).includes(slug);
                  return (
                    <button
                      key={slug}
                      type="button"
                      className={`pill${on ? " on" : ""}${moved ? " moved" : ""}`}
                      aria-pressed={on}
                      disabled={locked}
                      onClick={() => {
                        const next = on
                          ? chosen.filter((c) => c !== slug)
                          : [...chosen, slug].sort();
                        const copy = { ...doc.ingredient };
                        if (next.length) copy.allergens = next;
                        else delete copy.allergens;
                        setDoc({ ...doc, ingredient: copy });
                      }}
                    >
                      {allergenName(slug)}
                    </button>
                  );
                })}
              </div>
              <p className="hint">
                When in doubt, flag it. Halal follows from these rules plus the hidden
                list (rennet, alcohol, pork), so there is no separate switch.
              </p>
            </div>
          </section>

          <Terms
            doc={doc}
            published={published}
            clashes={preview.data?.clashes ?? []}
            locked={locked}
            onChange={(terms) => {
              const copy = { ...doc.ingredient };
              if (terms.length) copy.search_terms = terms;
              else delete copy.search_terms;
              setDoc({ ...doc, ingredient: copy });
            }}
          />

          <Nutrition doc={doc} published={published} locked={locked} onChange={setDoc} />

          <Measures doc={doc} published={published} locked={locked} onChange={setDoc} />
        </div>

        <aside className="side-col">
          <Impact
            entry={entry}
            impact={draft ? preview.data : undefined}
            pending={preview.isFetching}
            added={addedTerms(doc, published).filter(
              (term) =>
                !(preview.data?.clashes ?? []).some((c) =>
                  fold(c).includes(`'${fold(term)}'`),
                ),
            )}
            name={fields.name || before.name}
          />
          <section className="panel" aria-labelledby="photo">
            <h2 id="photo">Photo</h2>
            {photo ? (
              <img
                className="ph big"
                src={photo}
                alt={fields.image?.alt ?? ""}
                onError={(e) => {
                  e.currentTarget.style.visibility = "hidden";
                }}
              />
            ) : (
              <span className="ph big" aria-hidden="true" />
            )}
            <p className="hint">
              Ingredient photos go through photos.py, the same way as recipe photos.
            </p>
          </section>
          {draft && canEdit && draft.status === "draft" ? (
            <ChangesetBox
              changesetId={draft.changeset_id}
              dirty={dirty}
              add={(target) => api.addIngredient(target, id)}
              invalidate={() =>
                client.invalidateQueries({ queryKey: ["ingredient-draft", id] })
              }
            />
          ) : null}
        </aside>
      </div>
    </>
  );
}

function Seg<T extends string>({
  labelledBy,
  options,
  value,
  was,
  disabled,
  onChange,
}: {
  labelledBy: string;
  options: readonly (readonly [T, string])[];
  value: T | undefined;
  was: T | undefined;
  disabled: boolean;
  onChange: (value: T) => void;
}) {
  return (
    <div
      className={value !== was ? "seg ch" : "seg"}
      role="group"
      aria-labelledby={labelledBy}
    >
      {options.map(([key, label]) => (
        <button
          key={key}
          type="button"
          className={key === value ? "on" : undefined}
          aria-pressed={key === value}
          disabled={disabled}
          onClick={() => {
            onChange(key);
          }}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function Changes({
  changes,
  based,
}: {
  changes: ReturnType<typeof documentChanges>;
  based: number;
}) {
  return (
    <section className="panel compare catalog" aria-label={`Changes since v${based}`}>
      <h2>Changes since v{based}</h2>
      {changes.length === 0 ? (
        <p className="lede">Nothing changed yet.</p>
      ) : (
        <table>
          <tbody>
            {changes.map((change) => (
              <tr key={change.label}>
                <th scope="row">{change.label}</th>
                <td className="mv">
                  <span className="from">{change.was}</span>
                  <span className="arrow" aria-hidden="true">
                    →
                  </span>
                  <span>{change.now}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function Terms({
  doc,
  published,
  clashes,
  locked,
  onChange,
}: {
  doc: IngredientDocument;
  published: IngredientDocument;
  clashes: string[];
  locked: boolean;
  onChange: (terms: string[]) => void;
}) {
  const [typed, setTyped] = useState("");
  const terms = doc.ingredient.search_terms ?? [];
  const added = new Set(addedTerms(doc, published).map(fold));
  const add = () => {
    const term = typed.trim().toLowerCase();
    if (!term || terms.some((t) => fold(t) === fold(term))) return;
    onChange([...terms, term]);
    setTyped("");
  };
  return (
    <section className="panel" aria-labelledby="terms">
      <h2 id="terms">Search terms</h2>
      <p className="lede">
        Other names people type. Each term can belong to one ingredient only; the check
        refuses a clash.
      </p>
      <div className="pills">
        {terms.map((term) => (
          <span key={term} className={added.has(fold(term)) ? "term new" : "term"}>
            {term}
            {added.has(fold(term)) ? <b>new</b> : null}
            {locked ? null : (
              <button
                type="button"
                className="x"
                aria-label={`Remove ${term}`}
                onClick={() => {
                  onChange(terms.filter((t) => t !== term));
                }}
              >
                ×
              </button>
            )}
          </span>
        ))}
        {locked ? null : (
          <span className="termadd">
            <input
              aria-label="New search term"
              placeholder="+ Add a term"
              value={typed}
              maxLength={60}
              onChange={(e) => {
                setTyped(e.target.value);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  add();
                }
              }}
            />
            {typed.trim() ? (
              <button type="button" className="btn" onClick={add}>
                Add
              </button>
            ) : null}
          </span>
        )}
      </div>
      {clashes.map((clash) => (
        <p key={clash} className="problem" role="alert">
          {clash}
        </p>
      ))}
    </section>
  );
}

function DecimalField({
  label,
  hideLabel = false,
  unit,
  value,
  was,
  disabled,
  onChange,
}: {
  label: string;
  hideLabel?: boolean;
  unit: string;
  value: number | undefined;
  was: number | undefined;
  disabled: boolean;
  onChange: (value: number | undefined) => void;
}) {
  // Kept as text while typing, so "21." doesn't lose its point.
  const [text, setText] = useState(value === undefined ? "" : String(value));
  const moved = value !== was;
  return (
    <label>
      <span className={hideLabel ? "visually-hidden" : "fl"}>{label}</span>
      <span className={moved ? "iv unit ch" : "iv unit"}>
        <input
          inputMode="decimal"
          value={text}
          disabled={disabled}
          onChange={(e) => {
            const typed = e.target.value.replace(/[^\d.]/g, "");
            setText(typed);
            if (!typed) onChange(undefined);
            else if (/^\d+(\.\d*)?$/.test(typed)) onChange(Number(typed));
          }}
        />
        <span>{unit}</span>
      </span>
      {moved ? <span className="was2">was {was ?? "empty"}</span> : null}
    </label>
  );
}

function Nutrition({
  doc,
  published,
  locked,
  onChange,
}: {
  doc: IngredientDocument;
  published: IngredientDocument;
  locked: boolean;
  onChange: (doc: IngredientDocument) => void;
}) {
  const own = ownNutrients(doc);
  const was: Partial<NutrientEntry> = ownNutrients(published) ?? {};
  const variants = (doc.nutrients ?? []).filter((row) => row.id !== doc.ingredient.id);
  const edit = (change: Record<string, unknown>) => {
    onChange(
      withNutrients(doc, (entry) => {
        const merged: Record<string, unknown> = { ...entry, ...change };
        // An emptied field leaves the record, as the data files would.
        return Object.fromEntries(
          Object.entries(merged).filter(([, v]) => v !== undefined && v !== ""),
        ) as NutrientEntry;
      }),
    );
  };
  const record = (entry: Partial<NutrientEntry>) =>
    entry.fdc_id ? `${entry.fdc_id} · ${entry.fdc_name ?? ""}` : "none";
  return (
    <section className="panel" aria-labelledby="nutrition">
      <h2 id="nutrition">Nutrition per 100 g</h2>
      <p className="lede">
        From the USDA FoodData Central record named here. Recipes add these up for their
        per-serving numbers and badges.
      </p>
      {!own ? (
        <div className="emptyrec">
          <p>
            No nutrition record yet, so recipes that use this leave it out of their
            numbers.
          </p>
          {locked ? null : (
            <button
              type="button"
              className="btn"
              onClick={() => {
                edit({ state: "as-sold" });
              }}
            >
              Add a record
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="g2">
            <div>
              <span className="fl">USDA record</span>
              <div className="rec2">
                <input
                  aria-label="USDA record number"
                  className={own.fdc_id !== was.fdc_id ? "iv ch" : "iv"}
                  inputMode="numeric"
                  placeholder="FDC id"
                  value={own.fdc_id ?? ""}
                  disabled={locked}
                  onChange={(e) => {
                    const digits = e.target.value.replace(/\D/g, "").slice(0, 9);
                    edit({ fdc_id: digits ? Number(digits) : undefined });
                  }}
                />
                <input
                  aria-label="USDA record name"
                  className={own.fdc_name !== was.fdc_name ? "iv ch" : "iv"}
                  placeholder="Record name, as USDA writes it"
                  value={own.fdc_name ?? ""}
                  maxLength={200}
                  disabled={locked}
                  onChange={(e) => {
                    edit({ fdc_name: e.target.value });
                  }}
                />
              </div>
              {own.fdc_id !== was.fdc_id || own.fdc_name !== was.fdc_name ? (
                <span className="was2">was {record(was)}</span>
              ) : null}
            </div>
            <div>
              <span className="fl" id="state-label">
                State
              </span>
              <Seg
                labelledBy="state-label"
                options={STATES.map((s) => [s, words(s)] as const)}
                value={own.state as (typeof STATES)[number] | undefined}
                was={was.state as (typeof STATES)[number] | undefined}
                disabled={locked}
                onChange={(value) => {
                  edit({ state: value });
                }}
              />
            </div>
          </div>
          <div className="g4 gap">
            {NUMBERS.map(([key, label, unit]) => (
              <DecimalField
                key={key}
                label={label}
                unit={unit}
                value={own[key]}
                was={was[key]}
                disabled={locked}
                onChange={(value) => {
                  edit({ [key]: value });
                }}
              />
            ))}
            <div>
              <span className="fl" id="proxy-label">
                Closest record?
              </span>
              <Seg
                labelledBy="proxy-label"
                options={[
                  ["no", "No"],
                  ["yes", "Yes"],
                ]}
                value={own.proxy ? "yes" : "no"}
                was={was.proxy ? "yes" : "no"}
                disabled={locked}
                onChange={(value) => {
                  edit(
                    value === "yes"
                      ? { proxy: true }
                      : { proxy: undefined, proxy_reason: undefined },
                  );
                }}
              />
            </div>
          </div>
          {own.proxy ? (
            <label className="gap">
              <span className="fl">Why the closest record</span>
              <input
                className={own.proxy_reason !== was.proxy_reason ? "iv ch" : "iv"}
                placeholder="closest record: …"
                value={own.proxy_reason ?? ""}
                maxLength={200}
                disabled={locked}
                onChange={(e) => {
                  edit({ proxy_reason: e.target.value });
                }}
              />
            </label>
          ) : null}
        </>
      )}
      {variants.length ? (
        <p className="hint">
          Also holds {plural(variants.length, "variant record")} (
          {variants.map((row) => row.id).join(", ")}); edit those in the data file for
          now.
        </p>
      ) : null}
    </section>
  );
}

function Measures({
  doc,
  published,
  locked,
  onChange,
}: {
  doc: IngredientDocument;
  published: IngredientDocument;
  locked: boolean;
  onChange: (doc: IngredientDocument) => void;
}) {
  const id = doc.ingredient.id;
  const weights = doc.weights ?? [];
  const before = new Map(
    (published.weights ?? []).map((row) => [`${row.id}/${row.unit}`, row.grams]),
  );
  const put = (index: number, change: Partial<WeightEntry>) => {
    onChange(
      withWeights(
        doc,
        weights.map((row, i) => (i === index ? { ...row, ...change } : row)),
      ),
    );
  };
  const taken = new Set(weights.filter((w) => w.id === id).map((w) => w.unit));
  const free = UNITS.find((unit) => !taken.has(unit));
  return (
    <section className="panel" aria-labelledby="measures">
      <h2 id="measures">Kitchen measures</h2>
      <p className="lede">Grams per unit, so “1 cup” in a recipe turns into nutrition.</p>
      {weights.length === 0 ? (
        <p className="hint">No measures yet: recipes use grams.</p>
      ) : null}
      <div className="g4">
        {weights.map((row, index) => {
          const was = before.get(`${row.id}/${row.unit}`);
          return (
            <div key={`${row.id}/${row.unit}`} className="measure">
              <span className="fl">
                {row.id === id ? "" : `${words(row.id)} · `}1{" "}
                <select
                  aria-label="Unit"
                  value={row.unit}
                  disabled={locked}
                  onChange={(e) => {
                    put(index, { unit: e.target.value });
                  }}
                >
                  {[...new Set([row.unit, ...UNITS])].map((unit) => (
                    <option
                      key={unit}
                      value={unit}
                      disabled={
                        unit !== row.unit &&
                        weights.some((w) => w.id === row.id && w.unit === unit)
                      }
                    >
                      {words(unit).toLowerCase()}
                    </option>
                  ))}
                </select>
                {locked ? null : (
                  <button
                    type="button"
                    className="x"
                    aria-label={`Remove 1 ${row.unit}`}
                    onClick={() => {
                      onChange(
                        withWeights(
                          doc,
                          weights.filter((_, i) => i !== index),
                        ),
                      );
                    }}
                  >
                    ×
                  </button>
                )}
              </span>
              <DecimalField
                label={`Grams in 1 ${row.unit}`}
                hideLabel
                unit="g"
                value={row.grams}
                was={was}
                disabled={locked}
                onChange={(grams) => {
                  put(index, { grams: grams ?? 0 });
                }}
              />
            </div>
          );
        })}
        {locked || !free ? null : (
          <button
            type="button"
            className="pill add"
            onClick={() => {
              onChange(withWeights(doc, [...weights, { id, unit: free, grams: 0 }]));
            }}
          >
            + Add a measure
          </button>
        )}
      </div>
    </section>
  );
}

function Impact({
  entry,
  impact,
  pending,
  added,
  name,
}: {
  entry: CatalogEntry;
  impact: IngredientImpact | undefined;
  pending: boolean;
  added: string[];
  name: string;
}) {
  const count = impact?.recipes ?? entry.row.used_in;
  const more = count - entry.recipe_names.length;
  const affected = impact?.affected ?? [];
  const badges = badgeMoves(affected);
  const looser = affected.filter((r) => r.looser.length).length;
  const stricter = affected.filter((r) => r.stricter.length).length;
  const problems = [
    ...(impact?.load_error ? [impact.load_error] : []),
    ...(impact?.catalog_problems ?? []),
    ...(impact?.problems ?? []),
  ];
  return (
    <section className="panel" aria-labelledby="impact" aria-busy={pending}>
      <h2 id="impact">What this changes</h2>
      <p className="lede">
        {impact
          ? "Worked out from the draft as you type, against what the app shows now."
          : "Start a draft to see, as you type, what a change does to these recipes."}
      </p>
      <div className="big">{plural(count, "recipe")}</div>
      {count ? (
        <div className="rl">
          use {name.toLowerCase()}: {entry.recipe_names.join(", ")}
          {more > 0 ? ` and ${more} more` : ""}
        </div>
      ) : (
        <div className="rl">No recipe uses it yet.</div>
      )}
      {problems.map((problem) => (
        <p key={problem} className="problem" role="alert">
          {problem}
        </p>
      ))}
      {impact ? (
        <div className="imps">
          <Line
            label="Calories per serving"
            value={rangeText(range(affected, "kcal"), "kcal")}
          />
          <Line
            label="Protein per serving"
            value={rangeText(range(affected, "protein_g"), "g", 1)}
          />
          {badges.gains.map(([badge, n]) => (
            <Line key={badge} label={`Gain “${badge}”`} value={plural(n, "recipe")} />
          ))}
          <Line
            label="Lose a badge"
            value={
              badges.losses.length
                ? badges.losses.map(([badge, n]) => `${badge}: ${n}`).join(", ")
                : "None"
            }
            tone={badges.losses.length ? "down" : undefined}
          />
          <Line
            label="Food rules"
            value={
              looser || stricter
                ? [
                    looser ? `looser for ${plural(looser, "recipe")}` : "",
                    stricter ? `stricter for ${plural(stricter, "recipe")}` : "",
                  ]
                    .filter(Boolean)
                    .join(", ")
                : "No change"
            }
            tone={looser ? "down" : undefined}
          />
          <Line
            label="Search"
            value={
              added.length
                ? `${added.map((t) => `“${t}”`).join(", ")} now ${added.length === 1 ? "finds" : "find"} ${name.toLowerCase()}`
                : "No change"
            }
          />
        </div>
      ) : null}
    </section>
  );
}

function Line({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "up" | "down" | undefined;
}) {
  const shownTone =
    tone ?? (value.startsWith("+") ? "up" : value.startsWith("−") ? "down" : "");
  return (
    <div className="imp">
      <span>{label}</span>
      <b className={shownTone || undefined}>{value}</b>
    </div>
  );
}
