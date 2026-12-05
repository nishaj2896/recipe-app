import { useState } from "react";

import { Sheet } from "../app/Sheet";
import { useDevice } from "../store/device";
import styles from "./Nutrition.module.css";
import { NutritionBadges } from "./NutritionBadges";
import {
  ABOUT_NUMBERS,
  grams,
  type Nutrition,
  percentOf,
  REFERENCE_INTAKE_G,
} from "./nutrition";
import { nutritionBoxes } from "./boxes";

/**
 * Nutrition on the recipe screen (ADR-0020 rule 8, amended 4 Dec 2026):
 * "Per Serving · est." over a box each for protein, fibre, kcal, carbs, fat
 * and sugar, which opens a sheet with protein and fibre as % of reference intake,
 * calories, carbs, fat, sugar and the badges. The note sits behind the
 * sheet's "About these numbers" toggle, and the sheet always says the
 * numbers are estimates. The
 * servings stepper doesn't change these numbers.
 */
export function NutritionPanel({ nutrition }: { nutrition: Nutrition }) {
  const showCalories = useDevice((state) => state.showCalories);
  const [open, setOpen] = useState(false);
  const [about, setAbout] = useState(false);
  const boxes = nutritionBoxes(nutrition, showCalories);
  const small = [
    ...(showCalories
      ? [{ label: "Calories", value: `${String(nutrition.kcal)} kcal` }]
      : []),
    { label: "Carbs", value: grams(nutrition.carbs_g) },
    { label: "Fat", value: grams(nutrition.fat_g) },
    { label: "Sugar", value: grams(nutrition.sugar_g) },
  ];
  return (
    <section className={styles.panel} aria-label="Nutrition per serving">
      <button
        type="button"
        className={styles.boxesButton}
        aria-haspopup="dialog"
        onClick={() => {
          setOpen(true);
        }}
      >
        <span className={styles.boxesHead}>
          <span className={styles.stripTitle}>Per Serving · est.</span>
          <span className={styles.details}>
            Details <span aria-hidden="true">›</span>
          </span>
        </span>
        <span className={styles.boxes}>
          {boxes.map((box) => (
            <span
              key={box.label}
              className={styles.box}
              data-lead={box.lead || undefined}
            >
              <span className={styles.boxValue}>{box.value}</span>
              <span className={styles.boxLabel}>{box.label}</span>
            </span>
          ))}
        </span>
      </button>
      <Sheet
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        title="Nutrition per serving"
      >
        <div className={styles.sheet}>
          <button
            type="button"
            className={styles.info}
            aria-expanded={about}
            aria-controls="about-numbers"
            onClick={() => {
              setAbout((shown) => !shown);
            }}
          >
            <span aria-hidden="true">ⓘ</span> About these numbers
          </button>
          <ul id="about-numbers" className={styles.about} hidden={!about}>
            {ABOUT_NUMBERS.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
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
            Estimates, not medical advice. “About these numbers” says how they’re worked
            out.
          </p>
        </div>
      </Sheet>
    </section>
  );
}
