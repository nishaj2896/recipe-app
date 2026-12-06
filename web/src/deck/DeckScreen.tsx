import { AnimatePresence, m } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import type { RecipeCard } from "../api/client";
import { useCatalog, useIngredients } from "../api/queries";
import { SearchLink } from "../app/SearchLink";
import { Sheet } from "../app/Sheet";
import { haptic } from "../motion/haptics";
import { greetingFor } from "../pantry/greeting";
import { RecipeDetail } from "../recipe/RecipeDetail";
import { WEATHER_PICKS } from "../rules/labels";
import type { MoodScreenState } from "../rules/MoodScreen";
import { onlyRuleName } from "../rules/onlyShow";
import { foodRulesSummary, moodSummary, widened } from "../rules/summary";
import { HandoffPage } from "./HandoffPage";
import { handoffText, placesFor } from "./handoff";
import { type MoodPicks, noMood, useDevice } from "../store/device";
import { dealMessage, saveMessage, stepMessage } from "./announce";
import { BrowseCards, type BrowseCardsHandle } from "./BrowseCards";
import { endFace, needsMore } from "./browse";
import { CookingScene } from "./CookingScene";
import styles from "./DeckScreen.module.css";
import { Recap } from "./Recap";
import { RecipeFace } from "./RecipeFace";
import { type SearchRequest, searchFor } from "./searchRequest";
import { SwipeHint } from "./SwipeHint";
import { SearchError, useDeck } from "./useDeck";
import { spokenTime } from "../cook/durations";

/** Fetch the next page when this few recipes are left ahead. */
const REFILL_AT = 3;
/**
 * A first deck shorter than this, with moods or courses picked, offers to
 * deal again with fewer picks (ADR-0012 rule 13).
 */
const SHORT_DECK = 5;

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

/**
 * The deck (ADR-0006 rule 11): swipe left for the next recipe and right to
 * go back. A swipe never saves or hides a recipe, so none is lost; the
 * heart saves. Pages of 20 load as the end comes near.
 */
export function DeckScreen() {
  const hydration = useDevice((state) => state.hydration);
  const saved = useDevice((state) => state.saved);
  const pantry = useDevice((state) => state.pantry);
  const diet = useDevice((state) => state.diet);
  const jain = useDevice((state) => state.jain);
  const avoidAllergens = useDevice((state) => state.avoidAllergens);
  const avoidIngredients = useDevice((state) => state.avoidIngredients);
  const highProteinOnly = useDevice((state) => state.highProteinOnly);
  const highFibreOnly = useDevice((state) => state.highFibreOnly);
  const noOnionGarlic = useDevice((state) => state.noOnionGarlic);
  const halal = useDevice((state) => state.halal);
  const lighterCarbsOnly = useDevice((state) => state.lighterCarbsOnly);
  const ironRichOnly = useDevice((state) => state.ironRichOnly);
  const swipeHintSeen = useDevice((state) => state.swipeHintSeen);
  const { saveRecipe, unsaveRecipe, removeFromPantry, markSwipeHintSeen } =
    useDevice.getState();
  const catalog = useCatalog();
  const ingredients = useIngredients();
  const loaded = hydration !== "pending";

  // The search is read once, when the deck opens, so the deck never
  // reshuffles under the finger. The food rules and mood screens are screens
  // of their own, so coming back from either opens the deck afresh.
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

  const [round, setRound] = useState(0);
  // The place in the deal: 0 is the first recipe, cards.length the page
  // after the last. Kept with its deal (compared by value), so a new deal
  // starts at its first recipe in the same render.
  const dealKey = `${String(round)}:${JSON.stringify(search ?? null)}`;
  const [place, setPlace] = useState({ deal: dealKey, index: 0 });
  const index = place.deal === dealKey ? place.index : 0;
  const [sceneDoneFor, setSceneDoneFor] = useState<string | null>(null);
  // The recipe whose details are open over the deck, if any.
  const [about, setAbout] = useState<string | null>(null);
  // What a screen reader is told after each move and save (ADR-0006 rule 9).
  const [announcement, setAnnouncement] = useState("");
  const [announcedDeal, setAnnouncedDeal] = useState<string | null>(null);
  // The recipe the heart just saved, for the short "Saved" note.
  const [savedNote, setSavedNote] = useState<string | null>(null);
  const strip = useRef<BrowseCardsHandle>(null);
  const meal = useMemo(() => greetingFor(new Date()).meal, []);

  const deck = useDeck(search ?? null, round);
  const pages = useMemo(() => deck.data?.pages ?? [], [deck.data]);
  const firstPage = pages[0];

  // The deal's recipes in order, each once. Pages only add to the end, so a
  // place keeps its recipe as more arrive.
  const cards = useMemo(() => {
    const seen = new Set<string>();
    return pages
      .flatMap((page) => page.results)
      .filter((card) => {
        if (seen.has(card.id)) return false;
        seen.add(card.id);
        return true;
      });
  }, [pages]);
  // The places in the strip: the recipes, with the hand-off page before the
  // first one outside the picked mood (ADR-0012 rule 19).
  const moodPicked = mood.moods.length > 0;
  const places = useMemo(() => placesFor(cards, moodPicked), [cards, moodPicked]);
  const here = places[index];
  const current: RecipeCard | undefined = here?.kind === "card" ? here.card : undefined;

  const { hasNextPage, isFetchingNextPage, fetchNextPage } = deck;
  useEffect(() => {
    // After a failure only Try again fetches, so a Retry-After wait is kept.
    if (
      cards.length > 0 &&
      needsMore(index, places.length, REFILL_AT) &&
      hasNextPage &&
      !isFetchingNextPage &&
      !deck.isError
    ) {
      void fetchNextPage();
    }
  }, [
    index,
    cards.length,
    places.length,
    hasNextPage,
    isFetchingNextPage,
    fetchNextPage,
    deck.isError,
  ]);
  // The place after the last loaded recipe always exists: the closing page,
  // a note while the next page loads, or why it failed with Try again.
  const atEnd = endFace({ hasNextPage, failed: deck.isError && !isFetchingNextPage });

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
  const isSaved = current !== undefined && savedNow.has(current.id);
  const savedHere = cards.filter((card) => savedNow.has(card.id));

  // The cooking scene covers the first page of a deal only; later pages
  // load in the background as the end comes near.
  const waiting = search !== null && search !== undefined && !firstPage && !deck.isError;
  const showScene = waiting || (firstPage !== undefined && sceneDoneFor !== dealKey);

  // Each deal's first card is spoken once the cooking scene has gone, so a
  // screen reader hears every card, not just those after a move.
  if (firstPage && !showScene && announcedDeal !== dealKey) {
    setAnnouncedDeal(dealKey);
    setAnnouncement(dealMessage(cards));
  }

  const endText =
    atEnd === "closing"
      ? "That's every match for now."
      : atEnd === "loading"
        ? "Loading more recipes."
        : "Couldn't load more recipes.";

  // A next page that lands while "Finding more recipes…" (or Try again) is
  // on screen turns that place into a recipe: say which one, as a step would.
  const [waitingAt, setWaitingAt] = useState<string | null>(null);
  const placeKey = `${dealKey}:${String(index)}`;
  if (!here && atEnd !== "closing" && cards.length > 0 && waitingAt !== placeKey) {
    setWaitingAt(placeKey);
  }
  if (here && waitingAt === placeKey) {
    setWaitingAt(null);
    setAnnouncement(placeMessage(index));
  }

  /** What a screen reader hears on arriving at a place. */
  function placeMessage(at: number): string {
    const spot = places[at];
    if (spot?.kind === "handoff") return `${handoffText(mood, spot.inMood).title}.`;
    return stepMessage(spot?.card, (spot?.number ?? 0) - 1, endText);
  }

  function moved(to: number) {
    setPlace({ deal: dealKey, index: to });
    setSavedNote(null);
    markSwipeHintSeen();
    setAnnouncement(placeMessage(to));
  }

  function toggleSave(card: RecipeCard) {
    const now = !savedNow.has(card.id);
    if (now) saveRecipe(card.id);
    else unsaveRecipe(card.id);
    haptic.tap();
    setSavedNote(now ? card.id : null);
    setAnnouncement(saveMessage(card, now));
  }

  // The note fades after a moment.
  useEffect(() => {
    if (savedNote === null) return;
    const timer = setTimeout(() => {
      setSavedNote(null);
    }, 2600);
    return () => {
      clearTimeout(timer);
    };
  }, [savedNote]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      // Alt or Cmd with an arrow is the browser's back and forward, and a held
      // key repeats: neither should move the deck.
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
      // The right arrow goes forward, as a left swipe does.
      if (event.key === "ArrowRight") strip.current?.step("left");
      if (event.key === "ArrowLeft") strip.current?.step("right");
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  function retry() {
    void (pages.length > 0 ? deck.fetchNextPage() : deck.refetch());
  }

  function startOver() {
    setRound((value) => value + 1);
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
  // Only a first page that is the whole deal can be short.
  const short =
    wider !== null &&
    firstPage !== undefined &&
    firstPage.next_cursor === null &&
    firstPage.results.length < SHORT_DECK;

  const names = new Map((ingredients.data ?? []).map((item) => [item.id, item.name]));
  const rules = foodRulesSummary(
    {
      diet,
      jain,
      avoidAllergens,
      avoidIngredients,
      noOnionGarlic,
      halal,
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

  /** Why the deal or its next page failed, and how to try again. */
  function problem(onRetry: () => void) {
    return deck.error instanceof SearchError && deck.error.cursorRefused ? (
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
        <button type="button" className={styles.primary} onClick={onRetry}>
          Try again
        </button>
      </>
    ) : deck.error instanceof SearchError && deck.error.waitSeconds !== null ? (
      <BusyRetry
        // A new 503 restarts the countdown.
        key={deck.errorUpdatedAt}
        seconds={deck.error.waitSeconds}
        onRetry={onRetry}
      />
    ) : (
      <>
        <p>We couldn't find recipes just now.</p>
        <button type="button" className={styles.primary} onClick={onRetry}>
          Try again
        </button>
      </>
    );
  }

  function renderItem(at: number, isCurrent: boolean) {
    const spot = places[at];
    if (spot?.kind === "handoff") {
      const words = handoffText(mood, spot.inMood);
      return (
        <div className={styles.closing}>
          <HandoffPage
            next={places
              .slice(at + 1, at + 4)
              .flatMap((next) => (next.kind === "card" ? [next.card] : []))}
            title={words.title}
            message={words.message}
            button={words.button}
            onKeepGoing={() => strip.current?.step("left")}
          />
        </div>
      );
    }
    const card = spot?.card;
    if (card) {
      return (
        <article
          className={styles.card}
          aria-label={isCurrent ? card.name : undefined}
          aria-roledescription="recipe"
        >
          <RecipeFace
            card={card}
            categories={categories}
            moods={mood.moods}
            weatherBadge={weatherBadge}
          />
          {isCurrent && spot.number === 1 && !swipeHintSeen && <SwipeHint />}
        </article>
      );
    }
    if (atEnd === "loading") {
      return (
        <div className={styles.endFace} role="status">
          <p className={styles.muted}>Finding more recipes…</p>
        </div>
      );
    }
    if (atEnd === "error") {
      return (
        <div className={styles.endFace} role="alert">
          {problem(() => void deck.fetchNextPage())}
        </div>
      );
    }
    return (
      <div className={styles.closing}>
        <Recap
          cards={cards}
          saved={savedHere}
          onFirst={() =>
            strip.current?.jump(places.findIndex((place) => place.kind === "card"))
          }
          short={short ? { count: firstPage.results.length, onShowMore: showMore } : null}
          byId={byId}
        />
      </div>
    );
  }

  const position = here?.kind === "card" ? here.number : 0;

  return (
    <main className={styles.screen}>
      <header className={styles.header}>
        <Link to="/" className={styles.back} aria-label="Back to your pantry">
          <span aria-hidden="true">←</span>
        </Link>
        <div className={styles.heading}>
          <p className={styles.eyebrow}>
            {current
              ? `Your deck · ${String(position)} of ${String(cards.length)}`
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
      {cards.length > 0 && current && (
        <div className={styles.progress} aria-hidden="true">
          <m.span
            className={styles.progressFill}
            animate={{ scaleX: position / cards.length }}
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

      {deck.isError && cards.length === 0 && (
        <div className={styles.empty} role="alert">
          {problem(retry)}
        </div>
      )}

      {firstPage && !showScene && (
        <>
          {cards.length > 0 ? (
            <>
              <BrowseCards
                // A new deal is a new strip, starting at its first recipe.
                key={dealKey}
                ref={strip}
                index={index}
                last={places.length}
                onIndex={moved}
                onOpen={() => {
                  if (current) setAbout(current.id);
                }}
                renderItem={renderItem}
              />
              {current && swipeHintSeen && (
                <p className={styles.hint}>Swipe left for the next, right to go back</p>
              )}
              {savedNote !== null && current?.id === savedNote && (
                <p className={styles.savedNote}>
                  <span aria-hidden="true">♥</span> Saved to your cookbook ·{" "}
                  <Link to="/saved">View</Link>
                </p>
              )}
              {/* Always here, so the end place can still go back by button. */}
              <div className={styles.controls}>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="back"
                  aria-label="Previous recipe"
                  aria-keyshortcuts="ArrowLeft"
                  disabled={index === 0}
                  onClick={() => strip.current?.step("right")}
                >
                  ‹
                </button>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="save"
                  aria-label={current ? `Save ${current.name}` : "Save"}
                  aria-pressed={current ? isSaved : undefined}
                  disabled={!current}
                  onClick={() => {
                    if (current) toggleSave(current);
                  }}
                >
                  {isSaved ? "♥" : "♡"}
                </button>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="info"
                  aria-label={current ? `About ${current.name}` : "About"}
                  disabled={!current}
                  onClick={() => {
                    if (current) setAbout(current.id);
                  }}
                >
                  i
                </button>
                <button
                  type="button"
                  className={styles.round}
                  data-kind="next"
                  aria-label="Next recipe"
                  aria-keyshortcuts="ArrowRight"
                  disabled={index >= places.length}
                  onClick={() => strip.current?.step("left")}
                >
                  ›
                </button>
              </div>
              {current && (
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
                            className={styles.sheetSave}
                            aria-pressed={isSaved}
                            onClick={() => {
                              toggleSave(current);
                            }}
                          >
                            {isSaved ? "Saved" : "Save"}
                          </button>
                          <button
                            type="button"
                            className={styles.sheetNext}
                            onClick={() => {
                              setAbout(null);
                              strip.current?.step("left");
                            }}
                          >
                            Next recipe
                          </button>
                        </>
                      }
                    />
                  )}
                </Sheet>
              )}
            </>
          ) : (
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
                    Try every course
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
          )}
        </>
      )}

      <p className={styles.visuallyHidden} role="status">
        {announcement}
      </p>

      <AnimatePresence>
        {/* Only a failed first page ends the scene early: a next page that
            fails while it plays must not leave the deck hidden behind it. */}
        {showScene && !(deck.isError && cards.length === 0) && (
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
