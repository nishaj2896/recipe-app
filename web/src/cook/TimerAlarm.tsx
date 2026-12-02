import { useEffect } from "react";

import { soundAlarm } from "./alarm";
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
  const active = useTimers((state) => timersNeedChecking(state.timers, Date.now()));
  useEffect(() => {
    if (!active) return;
    const check = () => {
      const { ended, again } = useTimers.getState().ring(Date.now());
      if (ended.length + again.length === 0) return;
      soundAlarm();
      if (ended.length > 0)
        speak(ended.map((timer) => `${timer.name} is done.`).join(" "));
    };
    check();
    const every = setInterval(check, CHECK);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearInterval(every);
      document.removeEventListener("visibilitychange", check);
    };
  }, [active]);
  return null;
}
