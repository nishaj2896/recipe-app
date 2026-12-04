import styles from "./Nutrition.module.css";
import { type Badge, BADGE_LABELS } from "./nutrition";

/** The badges a recipe earns, in the API's order: protein first, then fibre. */
export function NutritionBadges({
  badges,
  only,
}: {
  badges: readonly Badge[];
  /** Limits which badges show, as the swipe card does with the "High" ones. */
  only?: readonly Badge[];
}) {
  const shown = only ? badges.filter((badge) => only.includes(badge)) : badges;
  if (shown.length === 0) return null;
  return (
    <ul className={styles.badges} aria-label="Nutrition badges">
      {shown.map((badge) => (
        <li key={badge} className={styles.badge} data-badge={badge}>
          {BADGE_LABELS[badge]}
        </li>
      ))}
    </ul>
  );
}
