import { useEffect, useState } from "react";

/**
 * Whether the screen is being kept on: "pending" until the browser answers,
 * then "held", or "unavailable" when the API is missing or the request is
 * refused (ADR-0016 rule 2).
 */
export type WakeLockStatus = "pending" | "held" | "unavailable";

function wakeLockApi(): WakeLock | undefined {
  return "wakeLock" in navigator ? navigator.wakeLock : undefined;
}

/**
 * Keeps the screen on while the calling screen is mounted. The browser drops
 * the lock whenever the page is hidden, so it is asked for again each time
 * the page becomes visible, and released on unmount. "held" means the browser
 * said yes; on some iOS versions the home-screen app says yes without keeping
 * the screen on, which no feature check can see.
 */
export function useScreenWakeLock(): WakeLockStatus {
  const [status, setStatus] = useState<WakeLockStatus>(() =>
    wakeLockApi() ? "pending" : "unavailable",
  );

  useEffect(() => {
    const api = wakeLockApi();
    if (!api) return;
    let mounted = true;
    let sentinel: WakeLockSentinel | null = null;
    let asking = false;

    const request = () => {
      if (asking || sentinel !== null || document.visibilityState !== "visible") return;
      asking = true;
      api.request("screen").then(
        (lock) => {
          asking = false;
          if (!mounted) {
            void lock.release().catch(() => undefined);
            return;
          }
          sentinel = lock;
          lock.addEventListener("release", () => {
            if (sentinel === lock) sentinel = null;
          });
          setStatus("held");
        },
        () => {
          asking = false;
          if (mounted) setStatus("unavailable");
        },
      );
    };

    request();
    document.addEventListener("visibilitychange", request);
    return () => {
      mounted = false;
      document.removeEventListener("visibilitychange", request);
      const lock = sentinel;
      sentinel = null;
      void lock?.release().catch(() => undefined);
    };
  }, []);

  return status;
}
