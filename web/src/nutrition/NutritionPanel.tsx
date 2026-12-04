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
  stripParts,
} from "./nutrition";

/**
 * Nutrition on the recipe screen (ADR-0020 rule 8, amended 4 Dec 2026): one
 * line, "Per serving · 26 g protein · 6.5 g fibre · 420 kcal", that opens a
 * sheet with protein and fibre as % of reference intake, calories, carbs,
 * fat, sugar and the badges. The note sits behind the sheet's (i) as "About
 * these numbers", and the sheet always says the numbers are estimates. The
 * servings stepper doesn't change these numbers.
 */
export function NutritionPanel({ nutrition }: { nutrition: Nutrition }) {
  const showCalories = useDevice((state) => state.showCalories);
  const [open, setOpen] = useState(false);
  const [about, setAbout] = useState(false);
  const parts = stripParts(nutrition, showCalories);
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
        className={styles.strip}
        aria-haspopup="dialog"
        onClick={() => {
          setOpen(true);
        }}
      >
        <span className={styles.stripText}>
          <span className={styles.stripTitle}>Per Serving · est.</span>
          <span className={styles.stripLine}>
            {parts.map((part, index) => (
              <span key={part.what}>
                {index > 0 ? " · " : ""}
                <span className={part.what === "kcal" ? undefined : styles.amount}>
                  {part.amount}
                </span>{" "}
                {part.what}
              </span>
            ))}
          </span>
        </span>
        <span className={styles.chevron} aria-hidden="true">
          ›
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
          {about && (
            <ul id="about-numbers" className={styles.about}>
              {ABOUT_NUMBERS.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          )}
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
