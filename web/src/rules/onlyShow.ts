import type { DeviceData } from "../store/device";

/**
 * The food rules screen's "Only show" switches that the device stores as
 * flags (ADR-0020 rules 7 and 9, ADR-0012 rule 15). "Quick" is
 * the mood screen's time, so it isn't here. Pure, for tests.
 */
export type OnlyShowKey =
  "highProteinOnly" | "highFibreOnly" | "ironRichOnly" | "lighterCarbsOnly";

export const ONLY_SHOW: readonly { key: OnlyShowKey; label: string; hint: string }[] = [
  {
    key: "highProteinOnly",
    label: "High protein",
    hint: "At least 20% of calories from protein",
  },
  {
    key: "highFibreOnly",
    label: "High fibre",
    hint: "At least 3 g of fibre per 100 kcal",
  },
  { key: "ironRichOnly", label: "Iron-rich", hint: "At least 4.2 mg of iron a serving" },
  {
    key: "lighterCarbsOnly",
    label: "Lighter on carbs",
    hint: "Under 30 g of carbs a serving, est.",
  },
];

/** The names of the switches that are on, in screen order. */
export function onlyShowNames(prefs: Partial<Pick<DeviceData, OnlyShowKey>>): string[] {
  return ONLY_SHOW.filter((item) => prefs[item.key] === true).map((item) => item.label);
}

/**
 * The "Only show" food rules to name when a deal comes back empty, or null
 * when none is on. Few recipes pass them, so an on rule is the likelier
 * reason than the pantry or the picks.
 */
export function onlyRuleName(
  prefs: Partial<Pick<DeviceData, OnlyShowKey>>,
): string | null {
  const names = onlyShowNames(prefs);
  if (names.length === 0) return null;
  const list =
    names.length === 1
      ? (names[0] ?? "")
      : `${names.slice(0, -1).join(", ")} and ${names.at(-1) ?? ""}`;
  return `${list} only`;
}
