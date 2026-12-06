import { useId, useRef, useState } from "react";

import { useIngredients } from "../api/queries";
import { useDevice } from "../store/device";
import {
  type BackupData,
  describeMerge,
  MAX_BACKUP_BYTES,
  mergeBackup,
  parseBackup,
} from "./backup";
import styles from "./BackupPanel.module.css";
import { saveBackup } from "./share";

type Step =
  | { kind: "idle" }
  | { kind: "confirm"; backup: BackupData; summary: string }
  | { kind: "done"; message: string }
  | { kind: "error"; message: string };

/** The parts of the device data a backup holds, read fresh from the store. */
function currentData(): BackupData {
  const state = useDevice.getState();
  return {
    pantry: state.pantry,
    outOfStaples: state.outOfStaples,
    saved: state.saved,
    hidden: state.hidden,
    diet: state.diet,
    jain: state.jain,
    avoidAllergens: state.avoidAllergens,
    avoidIngredients: state.avoidIngredients,
    noOnionGarlic: state.noOnionGarlic,
    halal: state.halal,
  };
}

/**
 * Back up and restore (ADR-0016 rules 6 to 8). `restoreOnly` is the offer on
 * a home-screen app's empty first screen, where there is nothing to back up.
 */
export function BackupPanel({ restoreOnly = false }: { restoreOnly?: boolean }) {
  const catalog = useIngredients();
  const hydration = useDevice((state) => state.hydration);
  const [step, setStep] = useState<Step>({ kind: "idle" });
  const picker = useRef<HTMLInputElement>(null);
  const headingId = useId();
  // A store that couldn't be read is never written (ADR-0006 rule 5).
  const canRestore = hydration === "ready";

  async function backUp() {
    if (await saveBackup(currentData()))
      setStep({ kind: "done", message: "Backup saved. Keep it somewhere safe." });
  }

  async function read(file: File) {
    if (file.size > MAX_BACKUP_BYTES) {
      setStep({ kind: "error", message: "This file is too big to be a backup." });
      return;
    }
    if (!catalog.data) {
      setStep({
        kind: "error",
        message: "We can't check the backup while the app is offline. Try again soon.",
      });
      return;
    }
    const known = {
      ingredients: new Set(catalog.data.map((item) => item.id)),
      staples: new Set(
        catalog.data.filter((item) => item.class === "S").map((item) => item.id),
      ),
    };
    const parsed = parseBackup(await file.text(), known);
    if (!parsed.ok) {
      setStep({ kind: "error", message: parsed.reason });
      return;
    }
    const device = currentData();
    const summary = describeMerge(device, mergeBackup(device, parsed.data));
    setStep(
      summary === null
        ? { kind: "done", message: "This phone already has everything in that backup." }
        : { kind: "confirm", backup: parsed.data, summary },
    );
  }

  function restore(backup: BackupData) {
    // Merged with the store as it is now, in case another tab changed it.
    useDevice.setState((state) => mergeBackup(state, backup));
    setStep({ kind: "done", message: "Restored. Nothing on this phone was removed." });
  }

  return (
    <section className={styles.panel} aria-labelledby={headingId}>
      <h2 id={headingId} className={styles.title}>
        {restoreOnly ? "Moving from Safari?" : "Your data on this phone"}
      </h2>
      <p className={styles.body}>
        {restoreOnly
          ? "Restore the backup you saved there to bring your cookbook and pantry here."
          : "Your cookbook, pantry and food rules live only on this phone. Save a backup file to keep a copy, or to move them."}
      </p>
      <div className={styles.actions}>
        {!restoreOnly && (
          <button
            type="button"
            className={styles.primary}
            onClick={() => {
              void backUp();
            }}
          >
            Back up
          </button>
        )}
        <button
          type="button"
          className={restoreOnly ? styles.primary : styles.secondary}
          disabled={!canRestore}
          onClick={() => picker.current?.click()}
        >
          Restore from backup
        </button>
        <input
          ref={picker}
          type="file"
          accept="application/json,.json"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            // The same file can be picked again after a Cancel.
            event.target.value = "";
            if (file) void read(file);
          }}
        />
      </div>
      <div aria-live="polite" className={styles.status}>
        {step.kind === "confirm" && (
          <div className={styles.confirm}>
            <p>{step.summary}</p>
            <div className={styles.actions}>
              <button
                type="button"
                className={styles.primary}
                onClick={() => {
                  restore(step.backup);
                }}
              >
                Restore
              </button>
              <button
                type="button"
                className={styles.secondary}
                onClick={() => {
                  setStep({ kind: "idle" });
                }}
              >
                Cancel
              </button>
            </div>
          </div>
        )}
        {step.kind === "done" && <p>{step.message}</p>}
        {step.kind === "error" && <p className={styles.error}>{step.message}</p>}
      </div>
    </section>
  );
}
