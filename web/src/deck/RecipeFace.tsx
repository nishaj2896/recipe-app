import type { RecipeCard } from "../api/client";
import { DishPhoto } from "../art/DishPhoto";
import { DishArt, IngredientArt } from "../art/IngredientArt";
import { NutritionBadges } from "../nutrition/NutritionBadges";
import { useChosenPills } from "../nutrition/useChosenPills";
import { CARD_BADGES, cardLine } from "../nutrition/nutrition";
import { cardFreeFromTags } from "../rules/freeFrom";
import { MOODS } from "../rules/labels";
import { type Mood, useDevice } from "../store/device";
import { moodPill } from "./handoff";
import { DIETS } from "./diets";
import { listNames } from "./names";
import styles from "./RecipeFace.module.css";

/** The match ring: how much of the recipe's core the pantry covers. */
function MatchRing({ percentage }: { percentage: number }) {
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const rounded = Math.round(percentage);
  return (
    <div className={styles.ring} aria-label={`${String(rounded)}% match`} role="img">
      <svg viewBox="0 0 64 64" width="72" height="72" aria-hidden="true">
        <circle cx="32" cy="32" r={radius} className={styles.ringTrack} />
        <circle
          cx="32"
          cy="32"
          r={radius}
          className={styles.ringFill}
          strokeDasharray={`${String((circumference * rounded) / 100)} ${String(circumference)}`}
        />
      </svg>
      <span className={styles.ringText} aria-hidden="true">
        {rounded}
        <small>%</small>
      </span>
    </div>
  );
}

/** What a recipe card shows: the dish, the match, and what you'd still need. */
export function RecipeFace({
  card,
  categories,
  moods = [],
  weatherBadge = "Weather pick",
}: {
  card: RecipeCard;
  /** Each ingredient's category id, so its drawing can fall back to the category's. */
  categories: ReadonlyMap<string, string>;
  /** The moods picked for this deck: the card shows the ones it has. */
  moods?: readonly Mood[];
  /** The badge on a card that suits the weather picked. */
  weatherBadge?: string;
}) {
  const showCalories = useDevice((state) => state.showCalories);
  const chosen = useChosenPills();
  const fits = moods.filter((mood) => card.moods.includes(mood));
  const pill = moodPill(card, moods);
  const otherMoods = pill && !pill.filled ? pill : null;
  // A few of the matched ingredients float over the dish, as garnish.
  const garnish = card.matched_ingredients.slice(0, 3);
  const onlyMissing =
    card.missing_ingredients.length === 1 ? card.missing_ingredients[0] : null;

  return (
    <>
      <div className={styles.art}>
        <span className={styles.garnish}>
          {garnish.map((item) => (
            <IngredientArt
              key={item.id}
              ingredientId={item.id}
              categoryId={categories.get(item.id) ?? ""}
              size={46}
            />
          ))}
        </span>
        {card.image ? (
          <DishPhoto
            key={card.image.url}
            {...card.image}
            recipeId={card.id}
            className={styles.photo}
            displayWidth={250}
            artSize={230}
          />
        ) : (
          <DishArt recipeId={card.id} size={230} />
        )}
        {card.weather_fit && <span className={styles.weather}>{weatherBadge}</span>}
        {card.match_percentage === null ? (
          <span className={styles.basics}>Pantry basics</span>
        ) : (
          <MatchRing percentage={card.match_percentage} />
        )}
      </div>

      <div className={styles.body}>
        {/* "High" badges and what it's free from; three at most, the
            ones you chose filled and first. */}
        <NutritionBadges
          badges={card.nutrition?.badges ?? []}
          only={CARD_BADGES}
          tags={cardFreeFromTags(
            card.allergens,
            cardIngredientIds(card),
            chosen.has("Gluten-free"),
            card.gluten_free_oats,
          )}
          chosen={chosen}
          max={3}
        />
        <h2 className={styles.name}>{card.name}</h2>
        {/* Time, calories, protein and fibre (ADR-0020 rule 8). */}
        <p className={styles.line}>
          <span aria-hidden="true">⏱</span>{" "}
          {cardLine(card.total_minutes, card.nutrition, showCalories)}
        </p>
        <div className={styles.chips}>
          <span className={styles.chip} data-diet={card.diet}>
            <span className={styles.dot} aria-hidden="true" />
            {DIETS[card.diet]}
          </span>
          {fits.map((mood) => (
            <span key={mood} className={styles.chip} data-mood>
              {MOODS[mood]}
            </span>
          ))}
          {/* Past the hand-off page: its own moods, so it's clear why it is
              here (ADR-0012 rule 19). */}
          {otherMoods && <span className={styles.chip}>{otherMoods.label}</span>}
          {card.plan_ahead && (
            <span className={styles.chip} data-plan-ahead>
              <span aria-hidden="true">⏳</span> Plan ahead: {card.plan_ahead.note}
            </span>
          )}
        </div>

        {card.matched_ingredients.length > 0 ? (
          <p className={styles.have}>
            You have <strong>{listNames(card.matched_ingredients)}</strong>
            {card.assumed_staples.length > 0 && " + staples"}
          </p>
        ) : (
          <p className={styles.have}>Made from staples you already have</p>
        )}

        {onlyMissing ? (
          <p className={styles.nudge}>
            Add <strong>{onlyMissing.name.toLowerCase()}</strong>{" "}
            <span aria-hidden="true">→</span> 100% match
          </p>
        ) : (
          card.missing_ingredients.length > 0 && (
            <p className={styles.missing}>
              Missing <strong>{listNames(card.missing_ingredients)}</strong>
            </p>
          )
        )}
      </div>
    </>
  );
}

/** Every ingredient on a card: core (matched or missing) plus assumed staples. */
function cardIngredientIds(card: RecipeCard): string[] {
  return [
    ...card.matched_ingredients,
    ...card.missing_ingredients,
    ...card.assumed_staples,
  ].map((item) => item.id);
}
