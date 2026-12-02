import { useEffect } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { servingsParam } from "../cook/servings";
import { RecipeDetail } from "./RecipeDetail";
import styles from "./RecipeScreen.module.css";

/** A saved recipe on its own screen, opened from the cookbook. */
export function RecipeScreen() {
  const { recipeId = "" } = useParams();
  // Set when Cook Mode was opened, so coming back keeps the servings.
  const [search] = useSearchParams();
  // A "Pairs well with" link opens another recipe on this same screen: start
  // it at the top, not at the scroll position of the last one.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [recipeId]);
  return (
    <main className={styles.screen}>
      <Link to="/saved" className={styles.back}>
        <span aria-hidden="true">←</span> Your cookbook
      </Link>
      <RecipeDetail
        key={recipeId}
        recipeId={recipeId}
        initialServings={servingsParam(search)}
      />
    </main>
  );
}
