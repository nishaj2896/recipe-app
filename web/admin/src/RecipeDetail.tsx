import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { api, ApiError } from "./api";
import {
  allergenName,
  cuisineName,
  DIET,
  ingredientLine,
  photoUrl,
  when,
  words,
} from "./format";
import { StatusChip } from "./StatusChip";
import type { Answers } from "./types";

export function RecipeDetail() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const asked = Number(params.get("version")) || undefined;
  const recipe = useQuery({
    queryKey: ["recipe", id, asked ?? "published"],
    queryFn: () => api.recipe(id, asked),
  });

  if (recipe.isPending) return <p className="empty">Loading…</p>;
  if (recipe.isError) {
    const missing =
      recipe.error instanceof ApiError && [404, 422].includes(recipe.error.status);
    return (
      <p className="empty" role="alert">
        {missing
          ? "There is no such recipe or version."
          : "The recipe didn’t load. Reload the page to try again."}
      </p>
    );
  }

  const data = recipe.data;
  const doc = data.document;
  const shown = data.versions.find((v) => v.version === data.version);
  const photo = photoUrl(data.id, doc.image?.version);
  const latest = data.versions[0]?.version ?? data.version;

  return (
    <>
      <nav className="crumb" aria-label="Breadcrumb">
        <Link to="/">Recipes</Link> / {cuisineName(doc.cuisine)} / {doc.name}
      </nav>
      <header className="head">
        <div className="hero">
          {photo ? (
            <img className="photo" src={photo} alt={doc.image?.alt ?? ""} />
          ) : (
            <span className="photo none" aria-hidden="true" />
          )}
          <div>
            <h1>{doc.name}</h1>
            <p className="sub">
              v{data.version} {shown?.status ?? ""}{" "}
              {shown?.published_at
                ? `${when(shown.published_at)} by ${shown.publisher ?? ""}`
                : ""}{" "}
              · id <span className="mono">{data.id}</span> · file {data.file} #
              {data.position}
            </p>
          </div>
        </div>
        <div className="actions">
          {shown ? <StatusChip status={shown.status} version={data.version} /> : null}
          {latest > 1 ? (
            <Link
              className="btn"
              to={`/recipes/${data.id}/compare?from=${Math.max(1, data.version - 1)}&to=${data.version === 1 ? 2 : data.version}`}
            >
              Compare versions
            </Link>
          ) : null}
          <EditButton id={data.id} />
        </div>
      </header>

      {data.version !== data.published_version ? (
        <p className="note" role="note">
          You are looking at v{data.version}. The app shows v{data.published_version}.{" "}
          <Link to={`/recipes/${data.id}`}>Show the published version</Link>
        </p>
      ) : null}

      <div className="grid">
        <section className="card doc" aria-label="Recipe">
          <div className="facts">
            {doc.serves ? <span className="chip ghost">Serves {doc.serves}</span> : null}
            {doc.prep_minutes !== undefined ? (
              <span className="chip ghost">Prep {doc.prep_minutes} m</span>
            ) : null}
            {doc.cook_minutes !== undefined ? (
              <span className="chip ghost">Cook {doc.cook_minutes} m</span>
            ) : null}
            {(doc.courses ?? []).length ? (
              <span className="chip ghost">
                {(doc.courses ?? []).map(words).join(" · ")}
              </span>
            ) : null}
            {(doc.moods ?? []).length ? (
              <span className="chip ghost">
                {(doc.moods ?? []).map(words).join(" · ")}
              </span>
            ) : null}
            {doc.image ? (
              <span className="chip ghost">Photo v. {doc.image.version.slice(0, 6)}</span>
            ) : null}
          </div>

          <h3>Ingredients</h3>
          <ul className="ing">
            {(doc.ingredients ?? []).map((item, index) => {
              const line = ingredientLine(item, data.ingredient_names);
              return (
                <li key={`${item.id}-${index}`}>
                  {line.name} <span>{line.measure}</span>
                </li>
              );
            })}
          </ul>

          <h3>Steps</h3>
          <ol className="steps">
            {(doc.steps ?? []).map((step, index) => (
              <li key={index}>{step}</li>
            ))}
          </ol>

          {Object.keys(data.pair_names).length ? (
            <>
              <h3>Pairs well with</h3>
              <p>
                {Object.entries(data.pair_names).map(([pair, name], index) => (
                  <span key={pair}>
                    {index ? ", " : ""}
                    <Link to={`/recipes/${pair}`}>{name}</Link>
                  </span>
                ))}
              </p>
            </>
          ) : null}

          <h3>Food rules, as the app answers them now</h3>
          {data.answers ? (
            <FoodRules answers={data.answers} />
          ) : (
            <p className="problem" role="alert">
              This version no longer reads against today’s catalog: {data.answers_problem}
            </p>
          )}
        </section>

        <aside className="card hist" aria-label="History">
          <h2>History</h2>
          <ol className="versions">
            {data.versions.map((v) => {
              const current = v.status === "published";
              return (
                <li key={v.version} className="ver">
                  <span className={current ? "knob" : "knob old"} aria-hidden="true" />
                  <div>
                    <div className="vt">
                      <b>v{v.version}</b>
                      <StatusChip status={v.status} />
                    </div>
                    <p className="vm">
                      {when(v.published_at ?? v.created_at)} · {v.publisher ?? v.author}
                      {v.based_on
                        ? ` · based on v${v.based_on}`
                        : v.version === 1
                          ? " · first import"
                          : ""}
                    </p>
                    <div className="links">
                      {v.version > 1 ? (
                        <Link
                          to={`/recipes/${data.id}/compare?from=${v.version - 1}&to=${v.version}`}
                        >
                          Compare with v{v.version - 1}
                        </Link>
                      ) : null}
                      {v.version !== data.version ? (
                        <Link to={`/recipes/${data.id}?version=${v.version}`}>View</Link>
                      ) : (
                        <span className="here">Showing</span>
                      )}
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
        </aside>
      </div>
    </>
  );
}

function FoodRules({ answers }: { answers: Answers }) {
  const allergens = answers.allergens.map(allergenName).join(", ") || "None";
  const rules: [string, string][] = [
    ["Diet", DIET[answers.diet] ?? answers.diet],
    ["Allergens", allergens],
    ["Gluten-free", answers.gluten_free ? "Yes" : "No"],
    ["Jain", answers.jain ? "Yes" : "No"],
    ["Halal", answers.halal ? "Yes" : "No"],
    ["Onion or garlic", answers.onion_garlic ? "Has it" : "None"],
    ["Iron-rich", answers.iron_rich ? "Yes" : "No"],
    ["Badges", answers.badges.map(words).join(", ") || "None"],
  ];
  return (
    <dl className="rules">
      {rules.map(([label, value]) => (
        <div className="rule" key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

// "Edit as draft" starts a draft (a copy of the published version) and opens
// the editor; with a draft already there it continues that one.
function EditButton({ id }: { id: string }) {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const draft = useQuery({
    queryKey: ["draft", id],
    queryFn: () => api.draft(id),
    enabled: me.data?.can_edit === true,
  });
  const client = useQueryClient();
  const navigate = useNavigate();
  const start = useMutation({
    mutationFn: () => api.startDraft(id),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["draft", id] });
      void navigate(`/recipes/${id}/edit`);
    },
  });
  if (!me.data?.can_edit) {
    return (
      <button type="button" className="btn" disabled title="Your role is read only">
        Edit as draft
      </button>
    );
  }
  if (draft.data) {
    return (
      <Link className="btn primary" to={`/recipes/${id}/edit`}>
        Continue draft v{draft.data.version}
      </Link>
    );
  }
  return (
    <button
      type="button"
      className="btn primary"
      disabled={draft.isPending || start.isPending}
      onClick={() => {
        start.mutate();
      }}
      title={start.error ? start.error.message : undefined}
    >
      Edit as draft
    </button>
  );
}
