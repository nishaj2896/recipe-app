import { AnimatePresence, m } from "motion/react";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import type { RecipeCard } from "../api/client";
import { useCatalog, useIngredients } from "../api/queries";
import { SearchLink } from "../app/SearchLink";
import { Sheet } from "../app/Sheet";
import { useAfterPaint } from "../motion/afterPaint";
import { greetingFor } from "../pantry/greeting";
import { RecipeDetail } from "../recipe/RecipeDetail";
import { WEATHER_PICKS } from "../rules/labels";
import type { MoodScreenState } from "../rules/MoodScreen";
import { onlyRuleName } from "../rules/onlyShow";
import { foodRulesSummary, moodSummary, widened } from "../rules/summary";
import { type MoodPicks, noMood, useDevice } from "../store/device";
import { dealMessage, swipeMessage, undoMessage } from "./announce";
import { CookingScene } from "./CookingScene";
import styles from "./DeckScreen.module.css";
import { Recap } from "./Recap";
import { RecipeFace } from "./RecipeFace";
import { type SearchRequest, searchFor } from "./searchRequest";
import type { Direction } from "./swipe";
import { SwipeCard, type SwipeCardHandle } from "./SwipeCard";
import { SwipeHint } from "./SwipeHint";
import { SearchError, useDeck } from "./useDeck";
import { spokenTime } from "../cook/durations";

interface Swipe {
  id: string;
  direction: Direction;
}

/** Whether a key press is someone typing, which never swipes or undoes. */
function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}

/** Cards drawn under the top one, to show the deck's depth. */
const STACK = 3;
/**
 * A first deck shorter than this, with moods or courses picked, offers to
 * deal again with fewer picks (ADR-0012 rule 13).
 */
const SHORT_DECK = 5;

/**
 * Shows its children from the second frame on. A fresh deal draws the top
 * card first and the cards under it a frame later, so the browser never lays
 * out the whole stack in one go (ADR-0006 rule 10).
 */
function AfterFirstPaint({ children }: { children: ReactNode }) {
  return useAfterPaint() ? children : null;
}

/**
 * The API is up but can't search right now (a 503). "Try again" waits as long
 * as its Retry-After asks: every open deck retrying at once would only keep a
 * recovering database busy (ADR-0013 rule 1).
 */
function BusyRetry({ seconds, onRetry }: { seconds: number; onRetry: () => void }) {
  const [left, setLeft] = useState(seconds);
  useEffect(() => {
    if (left <= 0) return;
    const timer = setTimeout(() => {
      setLeft(left - 1);
    }, 1000);
    return () => {
      clearTimeout(timer);
    };
  }, [left]);

  return (
    <>
      <p>Our kitchen is busy right now.</p>
      <p className={styles.muted}>Your pantry is safe. Give it a moment.</p>
      <button
        type="button"
        className={styles.primary}
        disabled={left > 0}
        onClick={onRetry}
      >
        {left > 0 ? `Try again in ${left} s` : "Try again"}
      </button>
    </>
  );
}

/** The swipe deck: right to save, left to skip, one deck of 20 at a time. */
export function DeckScreen() {
  const hydration = useDevice((state) => state.hydration);
  const saved = useDevice((state) => state.saved);
  const hidden = useDevice((state) => state.hidden);
  const pantry = useDevice((state) => state.pantry);
  const diet = useDevice((state) => state.diet);
  const jain = useDevice((state) => state.jain);
  const avoidAllergens = useDevice((state) => state.avoidAllergens);
  const avoidIngredients = useDevice((state) => state.avoidIngredients);
  const highProteinOnly = useDevice((state) => state.highProteinOnly);
  const highFibreOnly = useDevice((state) => state.highFibreOnly);
  const noOnionGarlic = useDevice((state) => state.noOnionGarlic);
  const lighterCarbsOnly = useDevice((state) => state.lighterCarbsOnly);
  const ironRichOnly = useDevice((state) => state.ironRichOnly);
  const swipeHintSeen = useDevice((state) => state.swipeHintSeen);
  const {
    saveRecipe,
    unsaveRecipe,
    hideRecipe,
    unhideRecipe,
    removeFromPantry,
    markSwipeHintSeen,
  } = useDevice.getState();
  const catalog = useCatalog();
  const ingredients = useIngredients();
  const loaded = hydration !== "pending";

  // The search and what was saved before are read once, when the deck opens:
  // swiping changes both, and the deck must not reshuffle under the finger.
  // The food rules and mood screens are screens of their own, so coming back
  // from either opens the deck afresh.
  const moodOnOpen = useMemo(
    () => (loaded ? useDevice.getState().mood : noMood),
    [loaded],
  );
  // Staples are sent last, if at all, when the pantry is over the limit.
  const stapleIds = useMemo(
    () =>
      new Set(
        (ingredients.data ?? [])
          .filter((item) => item.class === "S")
          .map((item) => item.id),
      ),
    [ingredients.data],
  );
  const searchOnOpen = useMemo(
    () => (loaded ? searchFor(useDevice.getState(), moodOnOpen, stapleIds) : undefined),
    [loaded, moodOnOpen, stapleIds],
  );
  // "Show more?" deals again with fewer picks; the saved picks stay as they are.
  const [widenedTo, setWidenedTo] = useState<{
    mood: MoodPicks;
    search: SearchRequest | null;
  } | null>(null);
  const mood = widenedTo?.mood ?? moodOnOpen;
  const search = widenedTo ? widenedTo.search : searchOnOpen;
  const savedOnOpen = useMemo(
    () => (loaded ? new Set(useDevice.getState().saved) : new Set<string>()),
    [loaded],
  );
  // A fresh deck is read again: it can deal recipes saved earlier this visit.
  const [savedOnFreshDeck, setSavedOnFreshDeck] = useState<Set<string> | null>(null);
  const savedBefore = savedOnFreshDeck ?? savedOnOpen;

  const [round, setRound] = useState(0);
  const [deckIndex, setDeckIndex] = useState(0);
  const [history, setHistory] = useState<Swipe[]>([]);
  const [sceneDoneFor, setSceneDoneFor] = useState<string | null>(null);
  // The recipe whose details are open over the deck, if any.
  const [about, setAbout] = useState<string | null>(null);
  // The card flying off: its choice is already stored, but it stays on top
  // until it has left the screen.
  const [flying, setFlying] = useState<string | null>(null);
  // What a screen reader is told after each swipe and undo (ADR-0006 rule 9).
  const [announcement, setAnnouncement] = useState("");
  const [announcedDeal, setAnnouncedDeal] = useState<string | null>(null);
  const top = useRef<SwipeCardHandle>(null);
  // The key handler is set up once, so it calls whichever undo is current.
  const latestUndo = useRef<() => void>(() => undefined);
  const meal = useMemo(() => greetingFor(new Date()).meal, []);

  const deck = useDeck(search ?? null, round);
  const pages = deck.data?.pages ?? [];
  const page = pages[deckIndex];
  const dealKey = `${String(round)}:${String(deckIndex)}`;

  const byId = useMemo(
    () => new Map((catalog.data ?? []).map((item) => [item.id, item])),
    [catalog.data],
  );
  const categories = useMemo(
    () => new Map([...byId].map(([id, item]) => [id, item.category.id])),
    [byId],
  );

  // Pantry ids the API now ignores because they were retired leave the
  // pantry, and the user is told which (ADR-0006 rule 5). A staple in the
  // pantry stays: the cook may add one on purpose (ADR-0002 rule 11), and it
  // is assumed either way. Only ids sent as pantry count: a retired
  // out-of-stock staple was never in the pantry.
  const firstPage = pages[0];
  const ignored = useMemo(
    () =>
      (firstPage?.ignored_ingredients ?? []).filter(
        (item) =>
          item.reason !== "not_staple" &&
          item.reason !== "now_staple" &&
          search?.ingredient_ids.includes(item.id),
      ),
    [firstPage, search],
  );
  useEffect(() => {
    for (const item of ignored) {
      if (useDevice.getState().pantry.includes(item.id)) removeFromPantry(item.id);
    }
  }, [ignored, removeFromPantry]);

  const finishScene = useCallback(() => {
    setSceneDoneFor(dealKey);
  }, [dealKey]);

  const savedNow = new Set(saved);
  const hiddenNow = new Set(hidden);
  const dealt = (page?.results ?? []).filter((card) => !savedBefore.has(card.id));
  const remaining = dealt.filter(
    (card) => card.id === flying || (!savedNow.has(card.id) && !hiddenNow.has(card.id)),
  );
  const current = remaining[0];
  const dealtIds = new Set(dealt.map((card) => card.id));
  const swipesHere = history.filter((swipe) => dealtIds.has(swipe.id));
  const savedHere = dealt.filter(
    (card) => savedNow.has(card.id) && swipesHere.some((swipe) => swipe.id === card.id),
  );

  const waiting = search !== null && search !== undefined && !page && !deck.isError;
  const showScene = waiting || (page !== undefined && sceneDoneFor !== dealKey);

  // Each deal's first card is spoken once the cooking scene has gone, so a
  // screen reader hears every card, not just those after a swipe.
  if (page && !showScene && announcedDeal !== dealKey) {
    setAnnouncedDeal(dealKey);
    setAnnouncement(dealMessage(remaining));
  }

  function swiped(card: RecipeCard, direction: Direction) {
    if (direction === "right") saveRecipe(card.id);
    else hideRecipe(card.id);
    markSwipeHintSeen();
    setFlying(card.id);
    setHistory((past) => [...past, { id: card.id, direction }]);
    setAnnouncement(swipeMessage(card, direction, remaining[1]));
  }

  function undo() {
    const last = swipesHere.at(-1);
    // Not while a card is in the air: the undo would be for that card.
    if (!last || flying !== null) return;
    if (last.direction === "right") unsaveRecipe(last.id);
    else unhideRecipe(last.id);
    setHistory((past) => past.filter((swipe) => swipe !== last));
    const card = dealt.find((item) => item.id === last.id);
    if (card) setAnnouncement(undoMessage(card, last.direction));
  }

  useEffect(() => {
    latestUndo.current = undo;
  });

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      // Alt or Cmd with an arrow is the browser's back and forward, and a held
      // key repeats: neither should skip a card.
      if (
        event.repeat ||
        event.altKey ||
        event.metaKey ||
        event.ctrlKey ||
        event.defaultPrevented ||
        // Not while a recipe's details are open over the deck.
        document.querySelector("dialog[open]")
      ) {
        return;
      }
      if (event.key === "ArrowRight") top.current?.fling("right");
      if (event.key === "ArrowLeft") top.current?.fling("left");
      if (event.key === "Backspace" && !isTyping(event.target)) latestUndo.current();
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  function dealMore() {
    setDeckIndex((index) => index + 1);
    if (pages.length <= deckIndex + 1) void deck.fetchNextPage();
  }

  function retry() {
    void (pages.length > 0 ? deck.fetchNextPage() : deck.refetch());
  }

  function startOver() {
    setSavedOnFreshDeck(new Set(useDevice.getState().saved));
    setRound((value) => value + 1);
    setDeckIndex(0);
  }

  const wider = widened(mood);
  function showMore() {
    if (!wider) return;
    setWidenedTo({
      mood: wider,
      search: searchFor(useDevice.getState(), wider, stapleIds),
    });
    startOver();
  }
  // Only the first deck is ever short: a deck of 20 has no next deck.
  const short =
    wider !== null && firstPage !== undefined && firstPage.results.length < SHORT_DECK;

  const names = new Map((ingredients.data ?? []).map((item) => [item.id, item.name]));
  const rules = foodRulesSummary(
    {
      diet,
      jain,
      avoidAllergens,
      avoidIngredients,
      noOnionGarlic,
      highProteinOnly,
      highFibreOnly,
      ironRichOnly,
      lighterCarbsOnly,
    },
    (id) => names.get(id),
  );
  const picks = moodSummary(mood);
  const badgeRule = onlyRuleName({
    highProteinOnly,
    highFibreOnly,
    ironRichOnly,
    lighterCarbsOnly,
  });
  const weatherBadge =
    mood.weather.length === 1 && mood.weather[0]
      ? WEATHER_PICKS[mood.weather[0]]
      : "Weather pick";

  if (search === null) {
    return (
      <main className={styles.screen}>
        <div className={styles.empty}>
          <h1 className={styles.emptyTitle}>Your pantry is empty</h1>
          <p className={styles.muted}>
            Add a few ingredients and we'll find what you can cook.
          </p>
          <Link to="/" className={styles.primary}>
            Fill your pantry
          </Link>
        </div>
      </main>
    );
  }

  const position = Math.min(dealt.length - remaining.length + 1, dealt.length);

  return (
    <main className={styles.screen}>
      <header className={styles.header}>
        <Link to="/" className={styles.back} aria-label="Back to your pantry">
          <span aria-hidden="true">←</span>
        </Link>
        <div className={styles.heading}>
          <p className={styles.eyebrow}>
            {current
              ? `Your deck · ${String(position)} of ${String(dealt.length)}`
              : "Your deck"}
          </p>
          <h1 className={styles.title}>
            {meal.charAt(0).toUpperCase() + meal.slice(1)} picks
          </h1>
        </div>
        <SearchLink className={styles.back} />
        <Link
          to="/saved"
          className={styles.heartsLink}
          aria-label={`Your cookbook: ${String(saved.length)} saved`}
        >
          <m.span
            key={saved.length}
            className={styles.hearts}
            initial={{ scale: saved.length > 0 ? 1.35 : 1 }}
            animate={{ scale: 1 }}
          >
            <span aria-hidden="true">♥</span> {saved.length}
          </m.span>
        </Link>
      </header>
      <nav className={styles.chips} aria-label="What this deck deals">
        <Link
          to="/food-rules"
          className={styles.chip}
          aria-label={`Your food rules: ${rules}`}
        >
          {rules}
        </Link>
        <Link
          to="/mood"
          state={{ fromDeck: true } satisfies MoodScreenState}
          className={styles.chip}
          data-active={picks !== null || undefined}
          aria-label={spokenTime(`Your picks: ${picks ?? "none"}`)}
        >
          {picks ?? "Pick a mood"}
        </Link>
      </nav>
      {dealt.length > 0 && current && (
        <div className={styles.progress} aria-hidden="true">
          <m.span
            className={styles.progressFill}
            animate={{ scaleX: (position - 1) / dealt.length }}
          />
        </div>
      )}

      {ignored.length > 0 && (
        <p className={styles.notice} role="status">
          We took {ignored.map((item) => item.name.toLowerCase()).join(", ")} out of your
          pantry: {ignored.length === 1 ? "it's" : "they're"} now assumed or no longer
          used.
        </p>
      )}

      {deck.isError && !page && (
        <div className={styles.empty} role="alert">
          {deck.error instanceof SearchError && deck.error.cursorRefused ? (
            <>
              <p>This deck has gone stale.</p>
              <button type="button" className={styles.primary} onClick={startOver}>
                Deal a fresh deck
              </button>
            </>
          ) : deck.error instanceof SearchError && deck.error.catalogUpdating ? (
            <>
              <p>The recipe list is updating.</p>
              <p className={styles.muted}>Try again in a minute.</p>
              <button type="button" className={styles.primary} onClick={retry}>
                Try again
              </button>
            </>
          ) : deck.error instanceof SearchError && deck.error.waitSeconds !== null ? (
            <BusyRetry
              // A new 503 restarts the countdown.
              key={deck.errorUpdatedAt}
              seconds={deck.error.waitSeconds}
              onRetry={retry}
            />
          ) : (
            <>
              <p>We couldn't find recipes just now.</p>
              <button type="button" className={styles.primary} onClick={retry}>
                Try again
              </button>
            </>
          )}
        </div>
      )}

      {page && !showScene && (
        <>
          {current ? (
            <>
              <div className={styles.stack}>
                <AfterFirstPaint key={dealKey}>
                  {remaining
                    .slice(1, STACK)
                    .reverse()
                    .map((card) => {
                      const depth = remaining.indexOf(card);
                      return (
                        <m.div
                          key={card.id}
                          className={styles.under}
                          aria-hidden="true"
                          animate={{ scale: 1 - depth * 0.05, y: depth * 16 }}
                        >
                          <RecipeFace
                            card={card}
                            categories={categories}
                            moods={mood.moods}
                            weatherBadge={weatherBadge}
                          />
                        </m.div>
                      );
                    })}
                </AfterFirstPaint>
                <SwipeCard
                  key={current.id}
                  ref={top}
                  label={current.name}
                  onSwipe={(direction) => {
                    swiped(current, direction);
                  }}
                  onGone={() => {
                    setFlying(null);
                  }}
                  onOpen={() => {
                    setAbout(current.id);
                  }}
                >
                  <RecipeFace
                    card={current}
                    categories={categories}
                    moods={mood.moods}
                    weatherBadge={weatherBadge}
                  />
                  {!swipeHintSeen && <SwipeHint />}
                </SwipeCard>
              </div>
              {swipeHintSeen && (
                <p className={styles.hint}>Swipe right to save, left to skip</p>
              )}
              <div className={styles.controls}>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="undo"
                  aria-label="Undo last swipe"
                  aria-keyshortcuts="Backspace"
                  disabled={swipesHere.length === 0 || flying !== null}
                  onClick={undo}
                >
                  ↺
                </button>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="skip"
                  aria-label={`Skip ${current.name}`}
                  aria-keyshortcuts="ArrowLeft"
                  onClick={() => top.current?.fling("left")}
                >
                  ✕
                </button>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="save"
                  aria-label={`Save ${current.name}`}
                  aria-keyshortcuts="ArrowRight"
                  onClick={() => top.current?.fling("right")}
                >
                  ♥
                </button>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="info"
                  aria-label={`About ${current.name}`}
                  onClick={() => {
                    setAbout(current.id);
                  }}
                >
                  i
                </button>
              </div>
              <Sheet
                open={about === current.id}
                onClose={() => {
                  setAbout(null);
                }}
                title="About this recipe"
              >
                {about === current.id && (
                  <RecipeDetail
                    recipeId={current.id}
                    nested
                    actions={
                      <>
                        <button
                          type="button"
                          className={styles.sheetSkip}
                          onClick={() => {
                            setAbout(null);
                            top.current?.fling("left");
                          }}
                        >
                          Skip
                        </button>
                        <button
                          type="button"
                          className={styles.sheetSave}
                          onClick={() => {
                            setAbout(null);
                            top.current?.fling("right");
                          }}
                        >
                          Save
                        </button>
                      </>
                    }
                  />
                )}
              </Sheet>
            </>
          ) : dealt.length === 0 && deckIndex === 0 ? (
            <div className={styles.empty}>
              <h2 className={styles.emptyTitle}>Nothing to cook yet</h2>
              {badgeRule ? (
                // Few recipes pass an "Only show" rule, so it is the likelier
                // reason than the pantry or the picks.
                <>
                  <p className={styles.muted}>No recipe matches with {badgeRule}.</p>
                  <Link to="/food-rules" className={styles.primary}>
                    Change food rules
                  </Link>
                </>
              ) : wider ? (
                <>
                  <p className={styles.muted}>
                    No recipe matches this pantry with these picks.
                  </p>
                  <button type="button" className={styles.primary} onClick={showMore}>
                    {wider.moods.length < mood.moods.length
                      ? "Try without moods"
                      : "Try every course"}
                  </button>
                </>
              ) : picks !== null ? (
                <>
                  <p className={styles.muted}>
                    No recipe matches this pantry with these picks.
                  </p>
                  <Link
                    to="/mood"
                    state={{ fromDeck: true } satisfies MoodScreenState}
                    className={styles.primary}
                  >
                    Change your picks
                  </Link>
                </>
              ) : (
                <>
                  <p className={styles.muted}>
                    No recipe matches this pantry. Add a few more ingredients and try
                    again.
                  </p>
                  <Link to="/" className={styles.primary}>
                    Add ingredients
                  </Link>
                </>
              )}
            </div>
          ) : (
            <Recap
              dealt={dealt.length}
              saved={savedHere}
              hasMore={page.next_cursor !== null}
              onDealMore={dealMore}
              short={
                short ? { count: firstPage.results.length, onShowMore: showMore } : null
              }
              byId={byId}
            />
          )}
        </>
      )}

      <p className={styles.visuallyHidden} role="status">
        {announcement}
      </p>

      <AnimatePresence>
        {showScene && !deck.isError && (
          <CookingScene
            key={dealKey}
            ingredients={pantry.flatMap((id) => byId.get(id) ?? [])}
            waiting={waiting}
            onDone={finishScene}
          />
        )}
      </AnimatePresence>
    </main>
  );
}
