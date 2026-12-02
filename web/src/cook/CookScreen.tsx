import { type PointerEvent, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import type { RecipeIngredient } from "../api/client";
import { useRecipe } from "../api/queries";
import { scaledAmount } from "../recipe/scale";
import styles from "./CookScreen.module.css";
import { servingsParam } from "./servings";
import { useScreenWakeLock } from "./wakeLock";

/** How far, in CSS pixels, a sideways swipe must travel to turn the card. */
const SWIPE = 60;

/**
 * Cook Mode (ADR-0016 rule 1): the recipe one card at a time, in large type,
 * with the screen kept on. Card 0 is "Get ready", listing every ingredient
 * with its amount for the servings chosen on the recipe screen; each step
 * follows on its own card.
 */
export function CookScreen() {
  const { recipeId = "" } = useParams();
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const recipe = useRecipe(recipeId);
  const lock = useScreenWakeLock();
  const [card, setCard] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const swipeFrom = useRef<{ x: number; y: number } | null>(null);
  const turned = useRef(false);

  const detail = recipe.data ?? null;
  const last = detail ? detail.steps.length : 0;
  const servings = servingsParam(search) ?? detail?.serves ?? null;

  const leave = () => {
    // Back to whatever opened Cook Mode, or to the recipe on a fresh tab.
    if (location.key === "default") {
      const query = servings === null ? "" : `?serves=${String(servings)}`;
      void navigate(`/recipe/${recipeId}${query}`, { replace: true });
    } else {
      void navigate(-1);
    }
  };
  const go = (to: number) => {
    turned.current = true;
    setCard(Math.max(0, Math.min(last, to)));
  };

  // A new card moves focus to its heading, so a screen reader reads it.
  useEffect(() => {
    if (turned.current) heading.current?.focus();
  }, [card]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // Alt+← and Cmd+← are the browser's Back: leave those to it.
      const modified = event.altKey || event.metaKey || event.ctrlKey || event.shiftKey;
      if (modified || event.defaultPrevented) return;
      if (event.key === "ArrowRight") setCard((at) => Math.min(last, at + 1));
      else if (event.key === "ArrowLeft") setCard((at) => Math.max(0, at - 1));
      else return;
      turned.current = true;
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [last]);

  if (recipe.isPending) {
    return (
      <main className={styles.screen}>
        <p className={styles.status}>Loading the recipe…</p>
      </main>
    );
  }
  if (recipe.isError || detail === null) {
    return (
      <main className={styles.screen}>
        <p className={styles.status} role="alert">
          {recipe.isError
            ? "We couldn't load this recipe."
            : "This recipe isn't available right now."}{" "}
          <button type="button" className={styles.link} onClick={leave}>
            Go back
          </button>
        </p>
      </main>
    );
  }

  const amountOf = (item: RecipeIngredient): string | null => {
    if (detail.serves === null || servings === null) return null;
    if (item.amount === null || item.unit === null) return "to taste";
    return scaledAmount(item.amount, item.unit, detail.serves, servings);
  };
  const onPointerDown = (event: PointerEvent) => {
    swipeFrom.current = { x: event.clientX, y: event.clientY };
  };
  const onPointerUp = (event: PointerEvent) => {
    const from = swipeFrom.current;
    swipeFrom.current = null;
    if (!from) return;
    const dx = event.clientX - from.x;
    const dy = event.clientY - from.y;
    // Mostly sideways only, so scrolling a long step never turns the card.
    if (Math.abs(dx) < SWIPE || Math.abs(dx) < 2 * Math.abs(dy)) return;
    go(dx < 0 ? card + 1 : card - 1);
  };

  const title = card === 0 ? "Get ready" : `Step ${String(card)} of ${String(last)}`;

  return (
    <main className={styles.screen}>
      <header className={styles.top}>
        <p className={styles.recipeName}>{detail.name}</p>
        <button type="button" className={styles.close} onClick={leave}>
          Close
        </button>
      </header>
      <div
        className={styles.progress}
        role="progressbar"
        aria-label="Progress"
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={card}
        aria-valuetext={title}
      >
        <span style={{ width: `${String(last === 0 ? 100 : (card / last) * 100)}%` }} />
      </div>
      {lock === "unavailable" && (
        <p className={styles.notice}>Your phone may lock the screen while you cook.</p>
      )}

      <section
        className={styles.card}
        aria-labelledby="cook-card-title"
        onPointerDown={onPointerDown}
        onPointerUp={onPointerUp}
        onPointerCancel={() => {
          swipeFrom.current = null;
        }}
      >
        <h1 id="cook-card-title" ref={heading} tabIndex={-1} className={styles.title}>
          {title}
        </h1>
        {card === 0 ? (
          <>
            {servings !== null && <p className={styles.serves}>For {servings}</p>}
            <ul className={styles.ingredients}>
              {detail.ingredients.map((item) => {
                const amount = amountOf(item);
                return (
                  <li key={item.id}>
                    <span>{item.name}</span>
                    {amount !== null && <span className={styles.amount}>{amount}</span>}
                  </li>
                );
              })}
            </ul>
          </>
        ) : (
          <p className={styles.step}>{detail.steps[card - 1]}</p>
        )}
      </section>

      <nav className={styles.buttons} aria-label="Steps">
        <button
          type="button"
          className={styles.back}
          disabled={card === 0}
          onClick={() => {
            go(card - 1);
          }}
        >
          Back
        </button>
        {card < last ? (
          <button
            type="button"
            className={styles.next}
            onClick={() => {
              go(card + 1);
            }}
          >
            {card === 0 ? "Start" : "Next"}
          </button>
        ) : (
          <button type="button" className={styles.next} onClick={leave}>
            Done
          </button>
        )}
      </nav>
    </main>
  );
}
