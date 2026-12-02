import { useEffect } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { clearServings, peekServings } from "../cook/handoff";
import { servingsParam } from "../cook/servings";
import { RecipeDetail } from "./RecipeDetail";
import styles from "./RecipeScreen.module.css";

/** A saved recipe on its own screen, opened from the cookbook. */
export function RecipeScreen() {
  const { recipeId = "" } = useParams();
  // Set when Cook Mode was opened, so coming back keeps the servings.
  const [search, setSearch] = useSearchParams();
  // Servings changed in Cook Mode, which was left with Back: shown at once,
  // then written into this screen's URL so a reload keeps them.
  const handed = peekServings(recipeId);
  useEffect(() => {
    if (handed === null) return;
    setSearch({ serves: String(handed) }, { replace: true });
    clearServings(recipeId);
  }, [handed, recipeId, setSearch]);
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
        initialServings={handed ?? servingsParam(search)}
      />
    </main>
  );
}
