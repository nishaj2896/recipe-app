import { useState } from "react";

import { saveBackup } from "../backup/share";
import { useDevice } from "../store/device";
import { promptInstall, useInstallWay } from "./install";
import styles from "./InstallNudge.module.css";

/**
 * After the first save: saved recipes live only on this phone, and an
 * installed app keeps its storage (Safari clears a site's after 7 days without
 * a visit). ADR-0006 rule 5. On iPhone the home-screen app starts empty, so
 * the tip says to back up here and restore there (ADR-0016 rule 8).
 */
export function InstallNudge() {
  const way = useInstallWay();
  const saved = useDevice((state) => state.saved.length);
  const dismissed = useDevice((state) => state.installNudgeDismissed);
  const dismiss = useDevice((state) => state.dismissInstallNudge);
  const [backedUp, setBackedUp] = useState(false);

  if (!way || saved === 0 || dismissed) return null;

  return (
    <aside className={styles.nudge} aria-label="Add to home screen">
      <img
        className={styles.icon}
        src="/icons/icon-192.png"
        alt=""
        width={44}
        height={44}
      />
      <div className={styles.text}>
        <p className={styles.title}>Keep your recipes on your home screen</p>
        {way === "ios" ? (
          <ol className={styles.steps}>
            <li>Back up here first: the home-screen app starts empty.</li>
            <li>
              Tap Share, then <strong>Add to Home Screen</strong>.
            </li>
            <li>
              Open the app and tap <strong>Restore from backup</strong>.
            </li>
          </ol>
        ) : (
          <p className={styles.body}>
            Install the app so your saves stay put and it opens like any other app.
          </p>
        )}
        <div className={styles.actions}>
          {way === "ios" ? (
            <button
              type="button"
              className={styles.install}
              onClick={() => {
                void saveBackup(useDevice.getState()).then(setBackedUp);
              }}
            >
              Back up
            </button>
          ) : (
            <button
              type="button"
              className={styles.install}
              onClick={() => {
                void promptInstall();
              }}
            >
              Install
            </button>
          )}
          <button type="button" className={styles.later} onClick={dismiss}>
            Not now
          </button>
        </div>
        <p className={styles.body} aria-live="polite">
          {backedUp && "Backup saved. Now add the app to your home screen."}
        </p>
      </div>
    </aside>
  );
}
