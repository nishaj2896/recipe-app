import { useEffect } from "react";

import { soundAlarm } from "./alarm";
import { useTimers } from "./timers";

/** How often, in milliseconds, to check whether a timer has ended. */
const CHECK = 500;

/**
 * Rings timers that have ended, wherever the cook is in the app. It checks
 * the clock against each end time, so a timer that ended while the screen
 * was locked rings as soon as the page runs again (ADR-0016 rule 4).
 */
export function TimerAlarm() {
  const running = useTimers((state) => state.timers.some((timer) => !timer.done));
  useEffect(() => {
    if (!running) return;
    const check = () => {
      if (useTimers.getState().ring(Date.now()) > 0) soundAlarm();
    };
    check();
    const every = setInterval(check, CHECK);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearInterval(every);
      document.removeEventListener("visibilitychange", check);
    };
  }, [running]);
  return null;
}
