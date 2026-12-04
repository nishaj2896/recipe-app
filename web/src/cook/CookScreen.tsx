import {
  type MouseEvent,
  type PointerEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import type { RecipeIngredient } from "../api/client";
import { useIngredients, useRecipe } from "../api/queries";
import { MAX_SERVINGS, MIN_SERVINGS, scaledAmount } from "../recipe/scale";
import { unlockAlarm } from "./alarm";
import styles from "./CookScreen.module.css";
import {
  findDurations,
  formatClock,
  formatSpan,
  spokenTime,
  timerLabel,
} from "./durations";
import { handOffServings } from "./handoff";
import { servingsParam } from "./servings";
import { canSpeak, primeSpeech, speak, stopSpeaking } from "./speak";
import { shareAmount, stepShares } from "./stepShare";
import { stepIngredients } from "./stepIngredients";
import { useTimers } from "./timers";
import { useNow } from "./useNow";
import { useScreenWakeLock } from "./wakeLock";

/** How far, in CSS pixels, a sideways swipe must travel to turn the card. */
const SWIPE = 60;
/** How far a pointer may move and still count as a tap. */
const TAP_SLOP = 10;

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
  const now = useNow(timers.some((timer) => !timer.done));
  const lock = useScreenWakeLock();
  const [card, setCard] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const swipeFrom = useRef<{ x: number; y: number } | null>(null);
  // Whether the last press moved, so a drag or scroll is never a tap.
  const moved = useRef(false);
  const turned = useRef(false);
  // Ingredients ticked off as added, by `${card}:${id}`; in memory only.
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());

  // Nothing keeps talking once Cook Mode closes.
  useEffect(() => stopSpeaking, []);

  const detail = recipe.data ?? null;
  const last = detail ? detail.steps.length : 0;
  const servings = servingsParam(search) ?? detail?.serves ?? null;
  const perStep = useMemo(
    () => (detail ? stepIngredients(detail.steps, detail.ingredients, catalog.data) : []),
    [detail, catalog.data],
  );
  const sharesPerStep = useMemo(
    () => (detail ? stepShares(detail.steps, detail.ingredients, catalog.data) : []),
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
  // On a step card, how much this step uses ("1 of 2 medium" when the
  // step says "one of the onions"); the Get ready card shows totals.
  const cardAmountOf = (item: RecipeIngredient): string | null => {
    const total = amountOf(item);
    const share = card === 0 ? undefined : sharesPerStep[card - 1]?.get(item);
    if (total === null || total === "to taste" || share === undefined) return total;
    // Step words are written for the recipe's own servings (rule 3).
    const scale = detail.serves && servings ? servings / detail.serves : 1;
    return shareAmount(share, total, item.unit, item.amount, scale);
  };
  const onPointerDown = (event: PointerEvent) => {
    swipeFrom.current = { x: event.clientX, y: event.clientY };
    moved.current = false;
  };
  const onPointerUp = (event: PointerEvent) => {
    const from = swipeFrom.current;
    swipeFrom.current = null;
    if (!from) return;
    const dx = event.clientX - from.x;
    const dy = event.clientY - from.y;
    moved.current = Math.abs(dx) > TAP_SLOP || Math.abs(dy) > TAP_SLOP;
    // Mostly sideways only, so scrolling a long step never turns the card.
    if (Math.abs(dx) < SWIPE || Math.abs(dx) < 2 * Math.abs(dy)) return;
    go(dx < 0 ? card + 1 : card - 1);
  };
  // A tap on the right half of the card, away from any button, goes on; on
  // the left half, back. A knuckle is enough (ADR-0018 rule 4).
  const onCardClick = (event: MouseEvent<HTMLElement>) => {
    if (moved.current) return;
    if ((event.target as Element).closest("button, a, input")) return;
    const box = event.currentTarget.getBoundingClientRect();
    go(event.clientX >= box.left + box.width / 2 ? card + 1 : card - 1);
  };
  const toggleTick = (key: string) => {
    setTicked((before) => {
      const after = new Set(before);
      if (!after.delete(key)) after.add(key);
      return after;
    });
  };
  /** A card's ingredients, ticked ones last, each a tap target (rule 5). */
  const ingredientRows = (items: readonly RecipeIngredient[]) =>
    [...items]
      .sort(
        (a, b) =>
          Number(ticked.has(`${String(card)}:${a.id}`)) -
          Number(ticked.has(`${String(card)}:${b.id}`)),
      )
      .map((item) => {
        const key = `${String(card)}:${item.id}`;
        const amount = cardAmountOf(item);
        const done = ticked.has(key);
        return (
          <li key={item.id}>
            <button
              type="button"
              className={styles.tick}
              aria-pressed={done}
              data-done={done || undefined}
              onClick={() => {
                toggleTick(key);
              }}
            >
              <span>{item.name}</span>
              {/* Read as "Paneer 200 g", not "Paneer200 g". */}{" "}
              {amount !== null && <span className={styles.amount}>{amount}</span>}
            </button>
          </li>
        );
      });

  const steps = card === 0 ? [] : (perStep[card - 1] ?? []);
  const durations = card === 0 ? [] : findDurations(detail.steps[card - 1] ?? "");
  const title = card === 0 ? "Get ready" : `Step ${String(card)} of ${String(last)}`;
  const listed = (items: readonly RecipeIngredient[]) =>
    items
      .map((item) => {
        const amount = cardAmountOf(item);
        return amount === null ? item.name : `${item.name}, ${amount}`;
      })
      .join(". ");
  // What the speaker button says (ADR-0018 rule 3).
  const spoken =
    card === 0
      ? `Get ready${servings === null ? "" : `, for ${String(servings)}`}. ${listed(detail.ingredients)}.`
      : `Step ${String(card)}. ${detail.steps[card - 1] ?? ""}${
          steps.length > 0 ? ` You need: ${listed(steps)}.` : ""
        }`;
  // A timer is named for the recipe and its step (rule 6).
  const timerName = `${detail.name} · step ${String(card)}`;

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
      {timers.length > 0 && (
        <ul className={styles.timers} aria-label="Timers">
          {timers.map((timer) =>
            timer.done ? (
              <li key={timer.id} className={styles.timerDone} role="alert">
                <span>{timer.name} is done</span>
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
                  {timer.name} ·{" "}
                  <span className={styles.clock}>
                    {formatClock((timer.endsAt - now) / 1000)}
                  </span>
                </span>
                <button
                  type="button"
                  className={styles.timerButton}
                  aria-label={`Stop the ${spokenTime(timer.name)} timer`}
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
        onClick={onCardClick}
      >
        <div className={styles.cardTop}>
          <h1 id="cook-card-title" ref={heading} tabIndex={-1} className={styles.title}>
            {title}
          </h1>
          {canSpeak() && (
            <button
              type="button"
              className={styles.speaker}
              aria-label="Read aloud"
              onClick={() => {
                speak(spoken);
              }}
            >
              <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true">
                <path d="M4 9v6h4l5 4V5L8 9H4z" fill="currentColor" />
                <path
                  d="M16 8.5a5 5 0 0 1 0 7M18.5 6a8.5 8.5 0 0 1 0 12"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                />
              </svg>
            </button>
          )}
        </div>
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
            <ul className={styles.ingredients} aria-label="Ingredients">
              {ingredientRows(detail.ingredients)}
            </ul>
          </>
        ) : (
          <>
            <p className={styles.step}>{detail.steps[card - 1]}</p>
            {steps.length > 0 && (
              <ul className={styles.stepAmounts} aria-label="In this step">
                {ingredientRows(steps)}
              </ul>
            )}
            {durations.length > 0 && (
              <div className={styles.startTimers}>
                {durations.map((duration, index) => {
                  const id = `${recipeId}:${String(card)}:${String(index)}`;
                  const running = timers.some((timer) => timer.id === id);
                  return (
                    <button
                      key={id}
                      type="button"
                      className={styles.startTimer}
                      disabled={running}
                      aria-label={spokenTime(
                        running
                          ? `${formatSpan(duration.seconds)} timer on`
                          : timerLabel(duration),
                      )}
                      onClick={() => {
                        // This tap is what lets the alarm, and the timer's
                        // spoken name, make a sound later (iOS needs a tap).
                        unlockAlarm();
                        primeSpeech();
                        startTimer(
                          {
                            id,
                            recipeId,
                            step: card,
                            label: formatSpan(duration.seconds),
                            // Two timers in one step need telling apart.
                            name:
                              durations.length > 1
                                ? `${timerName} · ${formatSpan(duration.seconds)}`
                                : timerName,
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
