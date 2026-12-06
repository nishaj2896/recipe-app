import { useMemo, useState } from "react";

import { useIngredients } from "../api/queries";
import { BackArrow } from "../app/BackArrow";
import { useLeave } from "../app/leave";
import { MAX_AVOIDED_INGREDIENTS } from "../deck/searchRequest";
import { searchIngredients } from "../pantry/search";
import { type Allergen, type NutritionPrefs, useDevice } from "../store/device";
import styles from "./Choices.module.css";
import { FREE_FROM, isFreeFrom, MORE_ALLERGENS, toggleFreeFrom } from "./freeFrom";
import { ALLERGENS, DIET_CHOICES, dietChoice, fromDietChoice } from "./labels";
import { ONLY_SHOW } from "./onlyShow";

/** "Quick" is the mood screen's time: on means 30 m or less. */
const QUICK = "30";

/**
 * The food rules (ADR-0012 rules 4 and 12): a diet, allergies and any other
 * ingredient to avoid. The deck never deals a recipe that breaks them.
 * Nothing is stored until Save, so Back keeps the rules as they were.
 */
export function FoodRulesScreen() {
  const hydration = useDevice((state) => state.hydration);
  // The form starts from the stored rules once they've been read.
  return hydration === "pending" ? null : <FoodRulesForm />;
}

function FoodRulesForm() {
  const stored = useDevice.getState();
  const { setFoodRules, markFoodRulesSeen, setNutritionPrefs, setMood } = stored;
  const firstTime = !stored.foodRulesSeen;
  const leave = useLeave();
  const ingredients = useIngredients();
  const [diet, setDiet] = useState(dietChoice(stored.diet, stored.jain));
  const [allergens, setAllergens] = useState<readonly Allergen[]>(stored.avoidAllergens);
  const [avoided, setAvoided] = useState<readonly string[]>(stored.avoidIngredients);
  const [noOnionGarlic, setNoOnionGarlic] = useState(stored.noOnionGarlic);
  const [halal, setHalal] = useState(stored.halal);
  const [nutrition, setNutrition] = useState<NutritionPrefs>({
    showCalories: stored.showCalories,
    highProteinOnly: stored.highProteinOnly,
    highFibreOnly: stored.highFibreOnly,
    ironRichOnly: stored.ironRichOnly,
    lighterCarbsOnly: stored.lighterCarbsOnly,
  });
  // On when the mood screen's time is 15 or 30 m, so the two never disagree.
  const quickBefore = stored.mood.time === "15" || stored.mood.time === QUICK;
  const [quick, setQuick] = useState(quickBefore);
  const moreCount = allergensIn(MORE_ALLERGENS);
  const [moreOpen, setMoreOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const [query, setQuery] = useState("");

  const byId = useMemo(
    () => new Map((ingredients.data ?? []).map((item) => [item.id, item])),
    [ingredients.data],
  );
  const live = useMemo(
    () => (ingredients.data ?? []).filter((item) => !avoided.includes(item.id)),
    [ingredients.data, avoided],
  );
  const matches = searchIngredients(live, query, 8);
  const count = allergens.length + avoided.length + (noOnionGarlic ? 1 : 0);
  // The API takes at most this many, so "+" stops offering more.
  const full = avoided.length >= MAX_AVOIDED_INGREDIENTS;

  function allergensIn(list: readonly Allergen[]): number {
    return list.filter((allergen) => allergens.includes(allergen)).length;
  }

  function toggleAllergen(allergen: Allergen) {
    setAllergens((list) =>
      list.includes(allergen)
        ? list.filter((item) => item !== allergen)
        : [...list, allergen],
    );
  }

  function save() {
    setFoodRules({
      ...fromDietChoice(diet),
      avoidAllergens: [...allergens],
      avoidIngredients: avoided.slice(-MAX_AVOIDED_INGREDIENTS),
      noOnionGarlic,
      halal,
    });
    setNutritionPrefs(nutrition);
    // Written only when the switch changed, so a "15 m" pick stays.
    if (quick !== quickBefore) setMood({ ...stored.mood, time: quick ? QUICK : "any" });
    leave();
  }

  return (
    <main className={styles.screen}>
      <div className={styles.body}>
        <header>
          <div className={styles.top}>
            {!firstTime && (
              <button
                type="button"
                className={styles.back}
                aria-label="Back without saving"
                onClick={leave}
              >
                <BackArrow />
              </button>
            )}
            <p className={styles.eyebrow}>{firstTime ? "Set up once" : "Your profile"}</p>
          </div>
          <h1 className={styles.title}>Your food rules</h1>
          <p className={styles.lead}>
            The deck never shows a recipe that breaks these. Change them any time from
            your profile on the pantry.
          </p>
        </header>

        <fieldset className={styles.section}>
          <legend className={styles.heading}>What do you eat?</legend>
          <div className={styles.rows}>
            {DIET_CHOICES.map((choice) => (
              <label key={choice.id} className={styles.row}>
                <input
                  type="radio"
                  name="diet"
                  className={styles.input}
                  checked={diet === choice.id}
                  onChange={() => {
                    setDiet(choice.id);
                  }}
                />
                <span className={styles.rowText}>
                  <span className={styles.rowLabel}>{choice.label}</span>
                  <span className={styles.rowHint}>{choice.hint}</span>
                </span>
                <span className={styles.dot} aria-hidden="true" />
              </label>
            ))}
          </div>
          {/* With any diet, so under the choices (ADR-0012 rule 16). */}
          <div className={styles.switches}>
            <Switch
              label="Halal"
              hint="No pork, alcohol, gelatin or animal rennet"
              checked={halal}
              onChange={setHalal}
            />
          </div>
        </fieldset>

        <section className={styles.section} aria-labelledby="free-from">
          <h2 id="free-from" className={styles.heading}>
            Free from{" "}
            <span className={styles.headingNote}>· never shown in your deck</span>
          </h2>
          <div className={styles.tiles}>
            {FREE_FROM.map((item) => {
              const on = isFreeFrom(item, { avoidAllergens: allergens, noOnionGarlic });
              return (
                <button
                  key={item.id}
                  type="button"
                  className={styles.tile}
                  aria-pressed={on}
                  onClick={() => {
                    const next = toggleFreeFrom(item, {
                      avoidAllergens: allergens,
                      noOnionGarlic,
                    });
                    setAllergens(next.avoidAllergens);
                    setNoOnionGarlic(next.noOnionGarlic);
                  }}
                >
                  <span className={styles.tileLabel}>{item.label}</span>
                  <span className={styles.tileHint}>{item.hint}</span>
                  <span className={styles.tick} aria-hidden="true" />
                </button>
              );
            })}
            <button
              type="button"
              className={styles.tile}
              data-more
              aria-expanded={moreOpen}
              aria-controls="more-allergens"
              onClick={() => {
                setMoreOpen((open) => !open);
              }}
            >
              <span className={styles.tileLabel}>
                {String(MORE_ALLERGENS.length)} more
                {moreCount > 0 && (
                  <span className={styles.tileCount}> · {String(moreCount)} on</span>
                )}
              </span>
              <span className={styles.tileHint}>
                Soy, sesame, fish, shellfish, mustard and other allergens
              </span>
              <span className={styles.chevron} aria-hidden="true" />
            </button>
          </div>
          <div
            id="more-allergens"
            className={styles.pills}
            role="group"
            aria-label="More allergens"
            hidden={!moreOpen}
          >
            {MORE_ALLERGENS.map((allergen) => (
              <button
                key={allergen}
                type="button"
                className={styles.pill}
                data-avoid
                aria-pressed={allergens.includes(allergen)}
                onClick={() => {
                  toggleAllergen(allergen);
                }}
              >
                {ALLERGENS[allergen]}
              </button>
            ))}
          </div>
          {allergens.includes("gluten") && (
            <p className={styles.callout} role="note">
              <strong>Hing</strong> (asafoetida) is often cut with wheat flour. Recipes
              with it still show, flagged: use a gluten-free brand.
            </p>
          )}
        </section>

        <section className={styles.section} aria-labelledby="avoid-more">
          <h2 id="avoid-more" className={styles.heading}>
            Anything else to avoid?
          </h2>
          {full ? (
            <p className={styles.note} role="note">
              You can avoid up to {MAX_AVOIDED_INGREDIENTS} ingredients. Remove one to add
              another.
            </p>
          ) : searching ? (
            <input
              type="search"
              className={styles.search}
              placeholder="Coconut, mushroom…"
              aria-label="Search an ingredient to avoid"
              // Opened by a tap on purpose, so typing can start at once.
              autoFocus
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
              }}
            />
          ) : (
            <button
              type="button"
              className={styles.addOther}
              onClick={() => {
                setSearching(true);
              }}
            >
              + Search any ingredient
            </button>
          )}
          {!full && query.trim() !== "" && (
            <div className={styles.pills} aria-label="Matching ingredients" role="group">
              {matches.length === 0 && (
                <p className={styles.note}>No ingredient matches “{query.trim()}”.</p>
              )}
              {matches.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={styles.pill}
                  aria-label={`Avoid ${item.name}`}
                  onClick={() => {
                    setAvoided((list) => [...list, item.id]);
                    setQuery("");
                  }}
                >
                  + {item.name}
                </button>
              ))}
            </div>
          )}
          {avoided.length > 0 && (
            <div className={styles.pills} aria-label="Ingredients you avoid" role="group">
              {avoided.map((id) => {
                // An id the catalog no longer lists still shows, by its id.
                const name = byId.get(id)?.name ?? id;
                return (
                  <button
                    key={id}
                    type="button"
                    className={styles.avoided}
                    aria-label={`Stop avoiding ${name}`}
                    onClick={() => {
                      setAvoided((list) => list.filter((item) => item !== id));
                    }}
                  >
                    {name} <span aria-hidden="true">✕</span>
                  </button>
                );
              })}
            </div>
          )}
          <p className={styles.note}>
            Ready-made items like curry paste or stock can hide allergens, so check their
            labels too.
          </p>
        </section>

        <fieldset className={styles.section}>
          <legend className={styles.heading}>
            Only show{" "}
            <span className={styles.headingNote}>· keeps your deck focused</span>
          </legend>
          <div className={styles.switches}>
            <Switch
              label="Quick"
              hint="30 m or less, start to finish"
              spoken="30 minutes or less, start to finish"
              checked={quick}
              onChange={setQuick}
            />
            {ONLY_SHOW.map((choice) => (
              <Switch
                key={choice.key}
                label={choice.label}
                hint={choice.hint}
                checked={nutrition[choice.key]}
                onChange={(checked) => {
                  setNutrition((now) => ({ ...now, [choice.key]: checked }));
                }}
              />
            ))}
          </div>
        </fieldset>

        <fieldset className={styles.section}>
          <legend className={styles.heading}>On cards and recipes</legend>
          <div className={styles.switches}>
            <Switch
              label="Show calories"
              hint="Protein, fibre and the rest always show."
              checked={nutrition.showCalories}
              onChange={(checked) => {
                setNutrition((now) => ({ ...now, showCalories: checked }));
              }}
            />
          </div>
        </fieldset>
      </div>
      <div className={styles.actions}>
        <button type="button" className={styles.primary} data-kind="save" onClick={save}>
          {count === 0 ? "Save" : `Save · avoiding ${String(count)}`}
        </button>
        {firstTime && (
          <button
            type="button"
            className={styles.link}
            onClick={() => {
              markFoodRulesSeen();
              leave();
            }}
          >
            Skip for now
          </button>
        )}
      </div>
    </main>
  );
}

/** One on/off row: a native checkbox announced as a switch. */
function Switch({
  label,
  hint,
  spoken,
  checked,
  onChange,
}: {
  label: string;
  hint: string;
  /** The hint as a screen reader should say it ("m" read as minutes). */
  spoken?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className={styles.switchRow}>
      <input
        type="checkbox"
        role="switch"
        className={styles.input}
        checked={checked}
        aria-description={spoken}
        onChange={(event) => {
          onChange(event.target.checked);
        }}
      />
      <span className={styles.rowText}>
        <span className={styles.rowLabel}>{label}</span>
        <span className={styles.rowHint} aria-hidden={spoken ? true : undefined}>
          {hint}
        </span>
      </span>
      <span className={styles.toggle} aria-hidden="true" />
    </label>
  );
}
