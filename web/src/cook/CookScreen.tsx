import { type PointerEvent, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import type { RecipeIngredient } from "../api/client";
import { useIngredients, useRecipe } from "../api/queries";
import { MAX_SERVINGS, MIN_SERVINGS, scaledAmount } from "../recipe/scale";
import { unlockAlarm } from "./alarm";
import styles from "./CookScreen.module.css";
import { findDurations, formatClock, formatSpan, timerLabel } from "./durations";
import { handOffServings } from "./handoff";
import { servingsParam } from "./servings";
import { stepIngredients } from "./stepIngredients";
import { useTimers } from "./timers";
import { useNow } from "./useNow";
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
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  // Opened straight from a link, with nothing in this tab to go back to.
  // Read once: changing the servings replaces the URL, which changes the key.
  const [fresh] = useState(() => location.key === "default");
  const recipe = useRecipe(recipeId);
  const catalog = useIngredients();
  const timers = useTimers((state) => state.timers);
  const { start: startTimer, remove: removeTimer } = useTimers.getState();
  const mine = timers.filter((timer) => timer.recipeId === recipeId);
  const now = useNow(mine.some((timer) => !timer.done));
  const lock = useScreenWakeLock();
  const [card, setCard] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const swipeFrom = useRef<{ x: number; y: number } | null>(null);
  const turned = useRef(false);

  const detail = recipe.data ?? null;
  const last = detail ? detail.steps.length : 0;
  const servings = servingsParam(search) ?? detail?.serves ?? null;
  const perStep = useMemo(
    () => (detail ? stepIngredients(detail.steps, detail.ingredients, catalog.data) : []),
    [detail, catalog.data],
  );

  const setServings = (to: number) => {
    // In the URL, so a reload keeps them, and handed to the recipe screen,
    // which Back can't change the URL of (ADR-0016 rule 1).
    setSearch({ serves: String(to) }, { replace: true });
    handOffServings(recipeId, to);
  };

  const leave = () => {
    // Back to whatever opened Cook Mode, or to the recipe on a fresh tab.
    if (fresh) {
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

  const steps = card === 0 ? [] : (perStep[card - 1] ?? []);
  const durations = card === 0 ? [] : findDurations(detail.steps[card - 1] ?? "");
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
      {mine.length > 0 && (
        <ul className={styles.timers} aria-label="Timers">
          {mine.map((timer) =>
            timer.done ? (
              <li key={timer.id} className={styles.timerDone} role="alert">
                <span>Step {timer.step} timer is done</span>
                <button
                  type="button"
                  className={styles.timerButton}
                  onClick={() => {
                    removeTimer(timer.id);
                  }}
                >
                  Dismiss
                </button>
              </li>
            ) : (
              <li key={timer.id} className={styles.timer}>
                <span>
                  Step {timer.step} ·{" "}
                  <span className={styles.clock}>
                    {formatClock((timer.endsAt - now) / 1000)}
                  </span>
                </span>
                <button
                  type="button"
                  className={styles.timerButton}
                  aria-label={`Stop the step ${String(timer.step)} timer`}
                  onClick={() => {
                    removeTimer(timer.id);
                  }}
                >
                  Stop
                </button>
              </li>
            ),
          )}
        </ul>
      )}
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
            {servings !== null && (
              <div className={styles.servings} role="group" aria-label="Servings">
                <span>For</span>
                <button
                  type="button"
                  className={styles.stepper}
                  aria-label="Fewer servings"
                  disabled={servings <= MIN_SERVINGS}
                  onClick={() => {
                    setServings(Math.max(MIN_SERVINGS, servings - 1));
                  }}
                >
                  −
                </button>
                <output className={styles.servingsCount} aria-live="polite">
                  {servings}
                </output>
                <button
                  type="button"
                  className={styles.stepper}
                  aria-label="More servings"
                  disabled={servings >= MAX_SERVINGS}
                  onClick={() => {
                    setServings(Math.min(MAX_SERVINGS, servings + 1));
                  }}
                >
                  +
                </button>
              </div>
            )}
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
          <>
            <p className={styles.step}>{detail.steps[card - 1]}</p>
            {steps.length > 0 && (
              <ul className={styles.stepAmounts} aria-label="In this step">
                {steps.map((item) => {
                  const amount = amountOf(item);
                  return (
                    <li key={item.id}>
                      <span>{item.name}</span>
                      {amount !== null && <span className={styles.amount}>{amount}</span>}
                    </li>
                  );
                })}
              </ul>
            )}
            {durations.length > 0 && (
              <div className={styles.startTimers}>
                {durations.map((duration, index) => {
                  const id = `${recipeId}:${String(card)}:${String(index)}`;
                  const running = mine.some((timer) => timer.id === id);
                  return (
                    <button
                      key={id}
                      type="button"
                      className={styles.startTimer}
                      disabled={running}
                      onClick={() => {
                        // This tap is what lets the alarm make a sound later.
                        unlockAlarm();
                        startTimer(
                          {
                            id,
                            recipeId,
                            step: card,
                            label: formatSpan(duration.seconds),
                          },
                          duration.seconds,
                        );
                      }}
                    >
                      {running
                        ? `${formatSpan(duration.seconds)} timer on`
                        : timerLabel(duration)}
                    </button>
                  );
                })}
              </div>
            )}
          </>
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
