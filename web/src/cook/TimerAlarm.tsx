import { useEffect } from "react";

import { soundAlarm } from "./alarm";
import { spokenTime } from "./durations";
import { speak } from "./speak";
import { timersNeedChecking, useTimers } from "./timers";

/** How often, in milliseconds, to check whether a timer has ended. */
const CHECK = 500;

/**
 * Rings timers that have ended, wherever the cook is in the app. It checks
 * the clock against each end time, so a timer that ended while the screen
 * was locked rings as soon as the page runs again (ADR-0016 rule 4). A timer
 * says its name when it ends and beeps again every 5 seconds for a minute,
 * until it's dismissed (ADR-0018 rule 6).
 */
export function TimerAlarm() {
  // Runs again whenever the timers change (start, ring, dismiss), and stops
  // checking by itself once no timer is running or still repeating.
  const timers = useTimers((state) => state.timers);
  useEffect(() => {
    if (!timersNeedChecking(timers, Date.now())) return;
    const check = () => {
      const now = Date.now();
      const { ended, again } = useTimers.getState().ring(now);
      if (!timersNeedChecking(useTimers.getState().timers, now)) stop();
      if (ended.length + again.length === 0) return;
      soundAlarm();
      if (ended.length > 0)
        // Read "Jollof rice · step 4" as "Jollof rice, step 4": some voices
        // say the middle dot out loud.
        speak(
          spokenTime(
            ended
              .map((timer) => `${timer.name.replaceAll(" · ", ", ")} is done.`)
              .join(" "),
          ),
        );
    };
    const every = setInterval(check, CHECK);
    const stop = () => {
      clearInterval(every);
      document.removeEventListener("visibilitychange", check);
    };
    document.addEventListener("visibilitychange", check);
    check();
    return stop;
  }, [timers]);
  return null;
}
