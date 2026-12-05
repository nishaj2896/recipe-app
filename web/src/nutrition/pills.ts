import { type Badge, BADGE_LABELS } from "./nutrition";

export interface Pill {
  label: string;
  /** Filled: an earned badge, or, with food rules given, one the user chose. */
  filled: boolean;
}

/**
 * The pills a recipe shows, three at most on the swipe card. Without
 * `chosen`, earned badges are filled and tags outlined, as in the nutrition
 * sheet. With it (the swipe card and the recipe page), a pill is filled only
 * when it matches a food rule the user picked, and those come first, so
 * the cap never hides what they asked for.
 */
export function pillsFor({
  badges,
  tags,
  chosen,
  max = Infinity,
}: {
  badges: readonly Badge[];
  tags: readonly string[];
  chosen?: ReadonlySet<string> | undefined;
  max?: number;
}): Pill[] {
  const all = [
    // Without food rules, only "High" badges are filled; "Source of" ones
    // and tags are outlined, as the nutrition panel always showed them.
    ...badges.map((badge) => ({
      label: BADGE_LABELS[badge],
      badge: badge.startsWith("high-"),
    })),
    ...tags.map((tag) => ({ label: tag, badge: false })),
  ];
  const pills = all.map(({ label, badge }) => ({
    label,
    filled: chosen ? chosen.has(baseLabel(label)) : badge,
  }));
  const ordered = chosen
    ? [...pills.filter((pill) => pill.filled), ...pills.filter((pill) => !pill.filled)]
    : pills;
  return ordered.slice(0, max);
}

/** "Gluten-free *" is still Gluten-free. */
export const baseLabel = (label: string) => label.replace(/ \*$/, "");

/** The pill labels the user's food rules ask for. */
export function chosenPills(rules: {
  highProteinOnly: boolean;
  highFibreOnly: boolean;
  avoidAllergens: readonly string[];
}): ReadonlySet<string> {
  return new Set([
    ...(rules.highProteinOnly ? [BADGE_LABELS["high-protein"]] : []),
    ...(rules.highFibreOnly ? [BADGE_LABELS["high-fibre"]] : []),
    ...(rules.avoidAllergens.includes("gluten") ? ["Gluten-free"] : []),
    ...(rules.avoidAllergens.includes("dairy") ? ["Dairy-free"] : []),
  ]);
}
