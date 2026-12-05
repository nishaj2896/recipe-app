import styles from "./Nutrition.module.css";
import { type Badge, BADGE_LABELS } from "./nutrition";

/**
 * The badges a recipe earns, in the API's order: protein first, then fibre.
 * Outlined tags such as "Gluten-free" (ADR-0012 rule 15) follow, quieter,
 * since they say what a recipe leaves out.
 */
export function NutritionBadges({
  badges,
  only,
  tags = [],
  max = Infinity,
}: {
  badges: readonly Badge[];
  /** Limits which badges show, as the swipe card does with the "High" ones. */
  only?: readonly Badge[];
  tags?: readonly string[];
  /** The most badges and tags together; badges come first. */
  max?: number;
}) {
  const shown = (only ? badges.filter((badge) => only.includes(badge)) : badges).slice(
    0,
    max,
  );
  const tagged = tags.slice(0, Math.max(0, max - shown.length));
  if (shown.length === 0 && tagged.length === 0) return null;
  return (
    <ul className={styles.badges} aria-label="Recipe badges">
      {shown.map((badge) => (
        <li key={badge} className={styles.badge} data-badge={badge}>
          {BADGE_LABELS[badge]}
        </li>
      ))}
      {tagged.map((tag) => (
        <li key={tag} className={styles.badge} data-tag>
          {tag}
        </li>
      ))}
    </ul>
  );
}
