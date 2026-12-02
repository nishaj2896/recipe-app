import { useEffect, useState } from "react";

/** The time now, in epoch milliseconds, updated while `ticking`. */
export function useNow(ticking: boolean, every = 250): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const tick = () => {
      setNow(Date.now());
    };
    // At once too: `now` may be from long before this timer started.
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, every);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [ticking, every]);
  return now;
}
