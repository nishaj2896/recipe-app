import { Link } from "react-router";

import type { RecipeCard } from "../api/client";
import type { MoodScreenState } from "../rules/MoodScreen";
import { DishFan } from "./Recap";
import styles from "./Recap.module.css";

interface Props {
  /** The recipes after the page, first first: the first three are fanned out. */
  next: readonly RecipeCard[];
  title: string;
  message: string;
  button: string;
  onKeepGoing: () => void;
}

/**
 * The page between the recipes in the picked mood and the rest of the
 * pantry's matches (ADR-0012 rule 19): what comes next fanned out, then a
 * way on and a way to change the mood. When nothing is in the mood, the
 * deal opens with it, so the deck never starts empty. It sits in the deck
 * like a recipe: a left swipe goes on, a right swipe goes back.
 */
export function HandoffPage({ next, title, message, button, onKeepGoing }: Props) {
  return (
    <section className={styles.recap} aria-labelledby="handoff-title">
      <DishFan cards={next} />
      <h1 id="handoff-title" className={styles.title}>
        {title}
      </h1>
      <p className={styles.subtitle}>{message}</p>
      <button type="button" className={styles.more} onClick={onKeepGoing}>
        {button}
      </button>
      <Link
        to="/mood"
        state={{ fromDeck: true } satisfies MoodScreenState}
        className={styles.secondary}
      >
        Change my mood
      </Link>
      <p className={styles.subtitle} aria-hidden="true">
        Or swipe left
      </p>
    </section>
  );
}
