import styles from "./Nutrition.module.css";
import { type Badge } from "./nutrition";
import { baseLabel, pillsFor } from "./pills";

/**
 * The badges a recipe earns, in the API's order (protein first, then fibre),
 * then tags such as "Gluten-free" (ADR-0012 rule 15). Without `chosen`,
 * earned badges are filled and tags outlined. With it, as on the swipe card
 * and the recipe page, only the pills that match the user's food rules are
 * filled, and they come first so the cap never hides them.
 */
export function NutritionBadges({
  badges,
  only,
  tags = [],
  chosen,
  max = Infinity,
  label = "Recipe badges",
}: {
  badges: readonly Badge[];
  /** Limits which badges show, as the swipe card does with the "High" ones. */
  only?: readonly Badge[];
  tags?: readonly string[];
  /** Pill labels the user's food rules ask for (see `chosenPills`). */
  chosen?: ReadonlySet<string> | undefined;
  /** The most badges and tags together. */
  max?: number;
  label?: string;
}) {
  const pills = pillsFor({
    badges: only ? badges.filter((badge) => only.includes(badge)) : badges,
    tags,
    chosen,
    max,
  });
  if (pills.length === 0) return null;
  return (
    <ul className={styles.badges} aria-label={label}>
      {pills.map((pill) => (
        <li
          key={pill.label}
          className={styles.badge}
          data-filled={pill.filled || undefined}
          aria-label={
            chosen && pill.filled ? `${baseLabel(pill.label)}, your choice` : undefined
          }
        >
          {baseLabel(pill.label)}
          {pill.label !== baseLabel(pill.label) && (
            // The footnote's star is visual only.
            <span aria-hidden="true">{" *"}</span>
          )}
        </li>
      ))}
    </ul>
  );
}
