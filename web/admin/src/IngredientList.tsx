// The ingredient catalog (approved mockup "ingredients"): find any of the
// 845 by name or search term, and filter for the clean-up work (no USDA
// record yet, no photo). The list is small enough to filter in the page.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { api } from "./api";
import { ALLERGEN_SLUGS, allergenName, DIET, ingredientPhotoUrl } from "./format";
import { useDebounced } from "./hooks";
import { dietTone, filterCatalog, NUTRITION_LABEL } from "./ingredientModel";
import type { CatalogRow } from "./types";

const PAGE = 100;

export function IngredientList() {
  const [params, setParams] = useSearchParams();
  const [typed, setTyped] = useState(params.get("q") ?? "");
  const q = useDebounced(typed, 200);
  const [shown, setShown] = useState(PAGE);
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: api.catalog });

  const filters = {
    category: params.get("category") ?? "",
    allergen: params.get("allergen") ?? "",
    nutrition: params.get("nutrition") ?? "",
    photo: params.get("photo") ?? "",
  };
  const all = catalog.data?.ingredients ?? [];
  const rows = filterCatalog(all, { q, ...filters });
  const noRecord = all.filter((row) => row.nutrition === "none").length;
  const noPhoto = all.filter((row) => !row.photo).length;

  const choose = (key: string, value: string) => {
    setShown(PAGE);
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  };

  return (
    <>
      <header className="head">
        <div>
          <h1>Ingredients</h1>
          <p className="sub">
            {catalog.data ? `${all.length.toLocaleString()} ingredients · ` : ""}every
            recipe is built from these. A change here reaches every recipe that uses the
            ingredient.
          </p>
        </div>
        <div className="actions">
          <button
            type="button"
            className="btn"
            disabled
            title="Adding a new ingredient comes after the catalog switch-over"
          >
            New ingredient
          </button>
        </div>
      </header>

      <div className="tools">
        <label className="search">
          <span aria-hidden="true">⌕</span>
          <input
            type="search"
            placeholder="Find by name or any search term (hing, atta, panir…)"
            aria-label="Search ingredients"
            value={typed}
            maxLength={100}
            onChange={(event) => {
              setTyped(event.target.value);
              setShown(PAGE);
            }}
          />
        </label>
        <Filter
          label="Category"
          value={filters.category}
          onChange={(v) => {
            choose("category", v);
          }}
          any={`All ${catalog.data?.categories.length ?? ""}`.trim()}
          options={(catalog.data?.categories ?? []).map((c) => [c.id, c.name])}
        />
        <Filter
          label="Allergen"
          value={filters.allergen}
          onChange={(v) => {
            choose("allergen", v);
          }}
          options={[
            ["none", "None"],
            ...ALLERGEN_SLUGS.map((slug): [string, string] => [slug, allergenName(slug)]),
          ]}
        />
        <Filter
          label="Nutrition"
          value={filters.nutrition}
          onChange={(v) => {
            choose("nutrition", v);
          }}
          options={[
            ["usda", "USDA record"],
            ["closest", "Closest record"],
            ["none", "None yet"],
          ]}
        />
        <Filter
          label="Photo"
          value={filters.photo}
          onChange={(v) => {
            choose("photo", v);
          }}
          options={[
            ["has", "Has a photo"],
            ["missing", "Missing"],
          ]}
        />
      </div>

      <div className="card tablewrap">
        {catalog.isError ? (
          <p className="empty" role="alert">
            The ingredients didn’t load. Reload the page to try again.
          </p>
        ) : catalog.isPending ? (
          <p className="empty">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="empty">No ingredient matches. Try another name or filter.</p>
        ) : (
          <table className="itab catalog">
            <thead>
              <tr>
                <th scope="col" className="phcol">
                  <span className="visually-hidden">Photo</span>
                </th>
                <th scope="col">Ingredient</th>
                <th scope="col">Category</th>
                <th scope="col">Diet</th>
                <th scope="col">Allergens</th>
                <th scope="col">Nutrition</th>
                <th scope="col" className="num">
                  Used in
                </th>
                <th scope="col">State</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, shown).map((row) => (
                <Row key={row.id} row={row} />
              ))}
            </tbody>
          </table>
        )}
      </div>
      {rows.length > shown ? (
        <div className="pager">
          <span className="sub">
            Showing {shown} of {rows.length}
          </span>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setShown(shown + PAGE);
            }}
          >
            Show more
          </button>
        </div>
      ) : null}
      {catalog.data ? (
        <p className="sub foothint">
          Filters for the clean-up work: “Nutrition: none yet” lists the {noRecord}{" "}
          ingredients with no USDA record; “Photo: missing” lists the {noPhoto} without a
          photo.
        </p>
      ) : null}
    </>
  );
}

function Filter({
  label,
  value,
  onChange,
  options,
  any = "Any",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: [string, string][];
  any?: string;
}) {
  return (
    <label className="filter">
      <span>{label}</span>
      <select
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        <option value="">{any}</option>
        {options.map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
}

function Row({ row }: { row: CatalogRow }) {
  const photo = ingredientPhotoUrl(row.id, row.photo);
  const extra = [
    row.ingredient_class === "S" ? "Staple" : "",
    row.jain ? "" : "Not Jain",
  ].filter(Boolean);
  return (
    <tr className={row.retired ? "retired" : undefined}>
      <td>
        {photo ? (
          <img
            className="ph"
            src={photo}
            alt=""
            loading="lazy"
            onError={(e) => {
              e.currentTarget.style.visibility = "hidden";
            }}
          />
        ) : (
          <span className="ph" aria-hidden="true" />
        )}
      </td>
      <td>
        <Link className="iname" to={`/ingredients/${row.id}`}>
          {row.name}
        </Link>
        <small>{row.search_terms.join(", ") || " "}</small>
      </td>
      <td>{row.category.name}</td>
      <td>
        <span className={`diet ${dietTone(row.diet)}`}>
          <i aria-hidden="true" />
          {DIET[row.diet] ?? row.diet}
        </span>
        {extra.length ? <small>{extra.join(" · ")}</small> : null}
      </td>
      <td>
        {row.allergens.length ? (
          row.allergens.map((slug) => (
            <span key={slug} className="al">
              {allergenName(slug)}
            </span>
          ))
        ) : (
          <span className="sub">None</span>
        )}
      </td>
      <td>
        <span className={`nut ${row.nutrition}`}>{NUTRITION_LABEL[row.nutrition]}</span>
      </td>
      <td className="num">{row.used_in}</td>
      <td>
        {row.retired ? (
          <span className="chip sup">Retired</span>
        ) : row.draft_status === "in_review" ? (
          <span className="chip warn">In review</span>
        ) : row.draft_status ? (
          <span className="chip draft">● Draft</span>
        ) : (
          <span className="chip pub">Published</span>
        )}
        <small>v{row.draft_version ?? row.published_version}</small>
      </td>
    </tr>
  );
}
