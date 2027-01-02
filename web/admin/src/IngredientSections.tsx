// A changeset's ingredient parts (approved mockup "ingredient changeset"):
// the food-safety lines of every recipe an ingredient change reaches,
// grouped so one tick confirms a group; the nutrition and badge moves; and
// the ingredient drafts themselves.

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api } from "./api";
import { Failure } from "./Failure";
import { when } from "./format";
import {
  badgeMoves,
  looserGroups,
  plural,
  tickBlocked,
  type Group,
} from "./ingredientModel";
import type {
  AffectedRecipe,
  ChangesetDetail as Detail,
  IngredientDraft,
  Me,
} from "./types";

function names(detail: Detail, ids: string[]): string {
  return ids
    .map(
      (id) =>
        detail.ingredients.find((d) => d.ingredient_id === id)?.document.ingredient
          .name ?? id,
    )
    .join(", ");
}

export function IngredientSafety({
  detail,
  me,
  onTicked,
}: {
  detail: Detail;
  me: Me | undefined;
  onTicked: (next: Detail) => void;
}) {
  const affected = detail.report?.affected ?? [];
  const groups = looserGroups(affected);
  const stricter = affected.filter((recipe) => recipe.stricter.length);
  return (
    <section
      className="card section"
      aria-label="Food safety of recipes that use these ingredients"
    >
      <h2>Food safety: recipes that use these ingredients</h2>
      <p className="sub">
        Every recipe that uses a changed ingredient, read with the new catalog. A looser
        answer means a user with that rule would now see the recipe. One tick confirms a
        group and records a tick on each of its recipes.
      </p>
      {groups.length === 0 && stricter.length === 0 ? (
        <p className="empty">No food-rule answer would change for these recipes.</p>
      ) : (
        <table className="safety">
          <thead>
            <tr>
              <th scope="col">Ingredient</th>
              <th scope="col">Answer after publish</th>
              <th scope="col">Recipes</th>
              <th scope="col">Reviewer</th>
            </tr>
          </thead>
          <tbody>
            {groups.map((group) => (
              <tr key={`${group.ingredients.join(",")}|${group.line}`}>
                <td className="v">{names(detail, group.ingredients)}</td>
                <td>
                  {group.line} <span className="chip warn">Looser</span>
                </td>
                <td>
                  <RecipeNames recipes={group.recipes} />
                </td>
                <td>
                  <GroupTick detail={detail} group={group} me={me} onTicked={onTicked} />
                </td>
              </tr>
            ))}
            {stricter.map((recipe) => (
              <tr key={`s-${recipe.id}`}>
                <td className="v">{names(detail, recipe.ingredients ?? [])}</td>
                <td>
                  {recipe.stricter.join("; ")} <span className="chip pub">Stricter</span>
                </td>
                <td>{recipe.name}</td>
                <td className="muted">No tick needed</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function RecipeNames({ recipes }: { recipes: AffectedRecipe[] }) {
  const shown = recipes.slice(0, 4).map((r) => r.name);
  return (
    <span>
      <b>{plural(recipes.length, "recipe")}</b>
      <small className="why">
        {shown.join(", ")}
        {recipes.length > shown.length
          ? ` and ${recipes.length - shown.length} more`
          : ""}
      </small>
    </span>
  );
}

function GroupTick({
  detail,
  group,
  me,
  onTicked,
}: {
  detail: Detail;
  group: Group;
  me: Me | undefined;
  onTicked: (next: Detail) => void;
}) {
  const [reason, setReason] = useState("");
  const open = group.lines.filter((line) => !detail.ticks.some((t) => t.line === line));
  const tick = useMutation({
    mutationFn: async () => {
      let last: Detail | undefined;
      for (const line of open) last = await api.tick(detail.id, line, reason.trim());
      return last;
    },
    onSuccess: (next) => {
      if (next) onTicked(next);
    },
  });
  if (open.length === 0) {
    const done = detail.ticks.find((t) => t.line === group.lines[0]);
    return (
      <div className="ticked">
        <span className="box on" aria-hidden="true">
          ✓
        </span>
        <div>
          <b>Confirmed</b>
          <small>{done ? `${done.actor} · ${when(done.at)}` : ""}</small>
        </div>
      </div>
    );
  }
  const authors = detail.ingredients
    .filter((d) => group.ingredients.includes(d.ingredient_id))
    .map((d) => d.author);
  const blocked = tickBlocked(detail, authors, me);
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
  // The owner may confirm their own change, with a reason for the audit log.
  const needsReason = me !== undefined && authors.includes(me.email);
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
          <b>Confirm for {plural(open.length, "recipe")}</b>
          <small>
            {needsReason
              ? "Your own change: say why it’s right"
              : "Ticking records your name on each"}
          </small>
        </span>
      </label>
      {needsReason ? (
        <input
          className="reason"
          aria-label="Why this change is right"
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

function move(pair: [number | null, number | null] | undefined, unit: string): string {
  if (!pair) return "";
  const [was, now] = pair;
  return `${was ?? "—"} → ${now ?? "—"} ${unit}`;
}

export function NutritionMoves({ detail }: { detail: Detail }) {
  const affected = (detail.report?.affected ?? []).filter(
    (recipe) =>
      Object.keys(recipe.nutrition).length ||
      recipe.notes.some((n) => n.includes("badge")),
  );
  const badges = badgeMoves(affected);
  return (
    <section className="card section" aria-label="Nutrition and badges">
      <h2>Nutrition and badges</h2>
      <p className="sub">
        Per serving, before and after.
        {badges.gains.length || badges.losses.length
          ? ` ${[
              ...badges.gains.map(([b, n]) => `${plural(n, "recipe")} gain “${b}”`),
              ...badges.losses.map(([b, n]) => `${plural(n, "recipe")} lose “${b}”`),
            ].join("; ")}.`
          : " No badge changes."}
      </p>
      {affected.length === 0 ? (
        <p className="empty">No recipe’s numbers move.</p>
      ) : (
        <table className="safety">
          <thead>
            <tr>
              <th scope="col">Recipe</th>
              <th scope="col">Calories</th>
              <th scope="col">Protein</th>
              <th scope="col">Badges</th>
            </tr>
          </thead>
          <tbody>
            {affected.slice(0, 200).map((recipe) => (
              <tr key={recipe.id}>
                <td className="v">
                  <Link to={`/recipes/${recipe.id}`}>{recipe.name}</Link>
                </td>
                <td>{move(recipe.nutrition.kcal, "kcal")}</td>
                <td>{move(recipe.nutrition.protein_g, "g")}</td>
                <td>
                  {recipe.notes
                    .filter((n) => n.includes("badge"))
                    .map((n) => n.replace(/^(gains|loses) the (.+) badge$/, "$1 $2"))
                    .join(", ")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {affected.length > 200 ? (
        <p className="sub">And {affected.length - 200} more.</p>
      ) : null}
    </section>
  );
}

export function IngredientMembers({
  detail,
  removable,
  onRemoved,
}: {
  detail: Detail;
  removable: boolean;
  onRemoved: () => void;
}) {
  return (
    <section className="card section" aria-label="Ingredients">
      <h2>Ingredients in this changeset</h2>
      <p className="sub">
        {detail.ingredient_publishing_on
          ? "Open one to see its draft."
          : "Ingredient publishing turns on at the catalog switch-over. Until then these can be checked and reviewed, not published."}
      </p>
      <ul className="members">
        {detail.ingredients.map((draft) => (
          <IngredientMember
            key={draft.ingredient_id}
            draft={draft}
            changeset={detail.id}
            removable={removable}
            onRemoved={onRemoved}
            check={detail.report?.ingredients?.find((i) => i.id === draft.ingredient_id)}
          />
        ))}
      </ul>
    </section>
  );
}

function IngredientMember({
  draft,
  changeset,
  removable,
  onRemoved,
  check,
}: {
  draft: IngredientDraft;
  changeset: string;
  removable: boolean;
  onRemoved: () => void;
  check: { recipes: number; problems: string[]; clashes: string[] } | undefined;
}) {
  const remove = useMutation({
    mutationFn: () => api.removeIngredient(changeset, draft.ingredient_id),
    onSuccess: onRemoved,
  });
  return (
    <li>
      <Link className="rname" to={`/ingredients/${draft.ingredient_id}`}>
        <span>
          {draft.document.ingredient.name}
          <small>
            v{draft.based_on} → {draft.status === "published" ? "published" : "draft"} v
            {draft.version}
            {check ? ` · reaches ${plural(check.recipes, "recipe")}` : ""}
            {draft.status !== "published" &&
            draft.based_on !== draft.published_version ? (
              <b className="behind"> · app now shows v{draft.published_version}</b>
            ) : null}
          </small>
        </span>
      </Link>
      <span className="changechips">
        {check && (check.problems.length || check.clashes.length) ? (
          <span className="chip stop">
            {plural(check.problems.length + check.clashes.length, "problem")}
          </span>
        ) : null}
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
      <Failure error={remove.error} />
    </li>
  );
}
