// How the admin writes values, in the app's own words: the labels come
// from the public app (ADR-0012 rule 1), so both say the same thing.

import { ALLERGENS, CUISINES, keysOf } from "../../src/rules/labels";

export const CUISINE_SLUGS = keysOf(CUISINES);

const FRACTIONS: Record<string, string> = {
  "0.25": "¼",
  "0.333": "⅓",
  "0.5": "½",
  "0.667": "⅔",
  "0.75": "¾",
};

export function amount(value: number | undefined): string {
  if (value === undefined) return "";
  const whole = Math.floor(value);
  const fraction = FRACTIONS[String(Math.round((value - whole) * 1000) / 1000)];
  if (fraction) return whole ? `${whole}${fraction}` : fraction;
  return String(value);
}

export function when(iso: string | null): string {
  if (!iso) return "never";
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

export function words(slug: string | null | undefined): string {
  if (!slug) return "";
  const text = slug.replace(/[-_]/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export const DIET: Record<string, string> = {
  vegan: "Vegan",
  vegetarian: "Vegetarian",
  egg: "Egg",
  non_veg: "Non-veg",
};

// A recipe's photo on the public image host (ADR-0010): the 400 px file is
// enough for the admin's thumbnails and header.
export function photoUrl(id: string, version: string | null | undefined): string | null {
  return version
    ? `https://images.stovekin.app/dishes/${encodeURIComponent(id)}/${encodeURIComponent(version)}/400.webp`
    : null;
}

// An ingredient's photo: same host, under ingredients/ (scripts/photos.py).
export function ingredientPhotoUrl(
  id: string,
  version: string | null | undefined,
): string | null {
  return version
    ? `https://images.stovekin.app/ingredients/${encodeURIComponent(id)}/${encodeURIComponent(version)}/400.webp`
    : null;
}

export const ALLERGEN_SLUGS = keysOf(ALLERGENS);

export function cuisineName(slug: string | null | undefined): string {
  if (!slug) return "";
  return (CUISINES as Record<string, string>)[slug] ?? words(slug);
}

export function allergenName(slug: string): string {
  return (ALLERGENS as Record<string, string>)[slug] ?? words(slug);
}

export function ingredientLine(
  item: {
    id: string;
    amount?: number;
    unit?: string;
    to_taste?: boolean;
    optional?: boolean;
    note?: string;
  },
  names: Record<string, string>,
): { name: string; measure: string } {
  const name = names[item.id] ?? words(item.id);
  const parts: string[] = [];
  if (item.amount !== undefined)
    parts.push([amount(item.amount), item.unit].filter(Boolean).join(" "));
  if (item.to_taste) parts.push("to taste");
  if (item.optional) parts.push("optional");
  if (item.note) parts.push(item.note);
  return { name, measure: parts.join(", ") };
}
