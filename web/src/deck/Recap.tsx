import { useState } from "react";
import { Link } from "react-router";

import type { CatalogIngredient, RecipeCard } from "../api/client";
import { DishPhoto } from "../art/DishPhoto";
import { DishArt, IngredientArt } from "../art/IngredientArt";
import { InstallNudge } from "../install/InstallNudge";
import styles from "./Recap.module.css";
import { shoppingList, shoppingText } from "./shopping";

interface Props {
  /** The deal's recipes, first first: the first three are fanned out. */
  cards: readonly RecipeCard[];
  /** The deal's recipes that are saved now, for the shopping list. */
  saved: readonly RecipeCard[];
  /** Back to the first recipe of the deal. */
  onFirst: () => void;
  /** The first deck ran short with moods or courses picked (ADR-0012 rule 13). */
  short: { count: number; onShowMore: () => void } | null;
  byId: ReadonlyMap<string, CatalogIngredient>;
}

/** Up to three dishes fanned out like cards: the first on top. */
export function DishFan({ cards }: { cards: readonly RecipeCard[] }) {
  return (
    <div className={styles.fan} aria-hidden="true">
      {cards.slice(0, 3).map((card, i) => (
        <div key={card.id} className={styles.fanPhoto} data-place={i}>
          {card.image ? (
            <DishPhoto
              {...card.image}
              recipeId={card.id}
              alt=""
              className={styles.fanImage}
              displayWidth={240}
              artSize={150}
            />
          ) : (
            <DishArt recipeId={card.id} size={150} />
          )}
        </div>
      ))}
    </div>
  );
}

/**
 * The page after the last recipe (ADR-0006 rule 11): the deal's first three
 * dishes fanned out, "That's every match for now", a way back to the first,
 * and what to buy for the recipes saved from this deal. It sits in the deck
 * like a recipe, so a right swipe goes back to the last one.
 */
export function Recap({ cards, saved, onFirst, short, byId }: Props) {
  const items = shoppingList(saved);
  const [shared, setShared] = useState<"copied" | "failed" | null>(null);

  async function share() {
    const text = shoppingText(items);
    try {
      if (typeof navigator.share === "function") {
        await navigator.share({ title: "Shopping list", text });
        return;
      }
      await navigator.clipboard.writeText(text);
      setShared("copied");
    } catch (error) {
      // Closing the share sheet isn't a failure.
      if (error instanceof DOMException && error.name === "AbortError") return;
      setShared("failed");
    }
  }

  return (
    <section className={styles.recap} aria-labelledby="recap-title">
      <DishFan cards={cards} />
      <h1 id="recap-title" className={styles.title}>
        That's every match <br />
        for now
      </h1>
      <p className={styles.subtitle}>
        {cards.length === 1
          ? "You've seen the one recipe for this pantry. Swipe right to look at it again."
          : `You've seen all ${String(cards.length)} recipes for this pantry. Swipe right to look back through them.`}
      </p>
      {saved.length > 0 && (
        <p className={styles.subtitle}>
          {`You saved ${String(saved.length)} ${saved.length === 1 ? "recipe" : "recipes"}.`}
        </p>
      )}
      <button type="button" className={styles.more} onClick={onFirst}>
        Back to No. 01
      </button>
      {saved.length > 0 && <InstallNudge />}

      {items.length > 0 && (
        <div className={styles.list}>
          <h2 className={styles.listTitle}>Shopping list from your saves</h2>
          <ul>
            {items.map((item) => (
              <li key={item.ingredient.id} className={styles.item}>
                <IngredientArt
                  ingredientId={item.ingredient.id}
                  categoryId={byId.get(item.ingredient.id)?.category.id ?? ""}
                  size={32}
                />
                <span className={styles.itemName}>{item.ingredient.name}</span>
                <span className={styles.itemCount}>
                  {item.recipes} {item.recipes === 1 ? "recipe" : "recipes"}
                </span>
              </li>
            ))}
          </ul>
          <button type="button" className={styles.share} onClick={() => void share()}>
            Share list
          </button>
          {shared && (
            <p className={styles.shared} role="status">
              {shared === "copied"
                ? "Copied to your clipboard."
                : "Couldn't share the list."}
            </p>
          )}
        </div>
      )}

      {short && (
        <p className={styles.subtitle}>
          Only {short.count} {short.count === 1 ? "recipe matches" : "recipes match"} your
          picks. Show more?
        </p>
      )}
      {short ? (
        <button type="button" className={styles.secondary} onClick={short.onShowMore}>
          Show more
        </button>
      ) : (
        <Link to="/" className={styles.secondary}>
          Add ingredients
        </Link>
      )}
      <Link to="/saved" className={styles.back}>
        Open your cookbook <span aria-hidden="true">→</span>
      </Link>
      <Link to="/" className={styles.back}>
        Back to your pantry
      </Link>
    </section>
  );
}
