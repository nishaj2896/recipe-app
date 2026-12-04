import { useDevice } from "../store/device";
import styles from "./Nutrition.module.css";
import { NutritionBadges } from "./NutritionBadges";
import {
  grams,
  type Nutrition,
  NUTRITION_NOTE,
  percentOf,
  REFERENCE_INTAKE_G,
} from "./nutrition";

/**
 * "Nutrition per serving" on the recipe screen (ADR-0020 rule 8): protein and
 * fibre first with % of reference intake, then calories, carbs, fat and
 * sugar, the badges, and always the note. The servings stepper doesn't
 * change these numbers.
 */
export function NutritionPanel({
  nutrition,
  Title,
}: {
  nutrition: Nutrition;
  Title: "h2" | "h4";
}) {
  const showCalories = useDevice((state) => state.showCalories);
  const small = [
    ...(showCalories
      ? [{ label: "Calories", value: `${String(nutrition.kcal)} kcal` }]
      : []),
    { label: "Carbs", value: grams(nutrition.carbs_g) },
    { label: "Fat", value: grams(nutrition.fat_g) },
    { label: "Sugar", value: grams(nutrition.sugar_g) },
  ];
  return (
    <section className={styles.panel} aria-labelledby="nutrition-title">
      <Title id="nutrition-title" className={styles.title}>
        Nutrition per serving
      </Title>
      <dl className={styles.big}>
        <div>
          <dt>Protein</dt>
          <dd>
            <span className={styles.bigValue}>{grams(nutrition.protein_g)}</span>
            <span className={styles.ri}>
              {percentOf(nutrition.protein_g, REFERENCE_INTAKE_G.protein)}% RI
            </span>
          </dd>
        </div>
        <div>
          <dt>Fibre</dt>
          <dd>
            <span className={styles.bigValue}>{grams(nutrition.fibre_g)}</span>
            <span className={styles.ri}>
              {percentOf(nutrition.fibre_g, REFERENCE_INTAKE_G.fibre)}% RI
            </span>
          </dd>
        </div>
      </dl>
      <dl className={styles.small}>
        {small.map((item) => (
          <div key={item.label}>
            <dt>{item.label}</dt>
            <dd>{item.value}</dd>
          </div>
        ))}
      </dl>
      <NutritionBadges badges={nutrition.badges} />
      <p className={styles.note}>
        {NUTRITION_NOTE} RI is the reference intake for an adult: 50 g protein, 30 g
        fibre.
      </p>
    </section>
  );
}
