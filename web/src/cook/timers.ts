import { create } from "zustand";

/** A kitchen timer started from a step (ADR-0016 rule 4, ADR-0018 rule 6). */
export interface CookTimer {
  /** `${recipeId}:${step}:${index}`: one timer per time in a step. */
  id: string;
  recipeId: string;
  /** The step it came from, counted from 1. */
  step: number;
  /** What it was started for, such as "15 min". */
  label: string;
  /** Its name, said when it ends: "Jollof rice · step 4". */
  name: string;
  /** When it rings, in epoch milliseconds: right even after the tab slept. */
  endsAt: number;
  /** Set once it has rung, until the cook dismisses it. */
  done: boolean;
  /** When the alarm last sounded for it, so it can repeat. */
  rangAt: number | null;
}

/** How often a rung timer sounds again, and for how long (ADR-0018 rule 6). */
export const REPEAT_EVERY_MS = 5_000;
export const REPEAT_FOR_MS = 60_000;

interface TimerState {
  timers: CookTimer[];
  start: (timer: Omit<CookTimer, "endsAt" | "done" | "rangAt">, seconds: number) => void;
  /** Stops a running timer or clears a rung one. */
  remove: (id: string) => void;
  /**
   * Marks every timer whose time has come, and returns the timers to sound
   * now: those that just ended, and rung ones due a repeat.
   */
  ring: (now: number) => { ended: CookTimer[]; again: CookTimer[] };
}

/**
 * Running timers, in memory only: they last while the app is open and are
 * lost on reload, by design (ADR-0016 rule 4). Not part of the device data.
 */
export const useTimers = create<TimerState>()((set, get) => ({
  timers: [],
  start: (timer, seconds) => {
    set(({ timers }) => ({
      timers: [
        ...timers.filter((other) => other.id !== timer.id),
        { ...timer, endsAt: Date.now() + seconds * 1000, done: false, rangAt: null },
      ],
    }));
  },
  remove: (id) => {
    set(({ timers }) => ({ timers: timers.filter((timer) => timer.id !== id) }));
  },
  ring: (now) => {
    const ended = get().timers.filter((timer) => !timer.done && timer.endsAt <= now);
    const again = get().timers.filter(
      (timer) =>
        timer.done &&
        timer.rangAt !== null &&
        now - timer.endsAt < REPEAT_FOR_MS &&
        now - timer.rangAt >= REPEAT_EVERY_MS,
    );
    const ids = new Set([...ended, ...again].map((timer) => timer.id));
    if (ids.size > 0)
      set(({ timers }) => ({
        timers: timers.map((timer) =>
          ids.has(timer.id) ? { ...timer, done: true, rangAt: now } : timer,
        ),
      }));
    return { ended, again };
  },
}));

/** Whether any timer is running, or rung and still repeating its alarm. */
export function timersNeedChecking(timers: readonly CookTimer[], now: number): boolean {
  return timers.some((timer) => !timer.done || now - timer.endsAt < REPEAT_FOR_MS);
}
