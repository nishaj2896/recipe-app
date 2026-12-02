import { create } from "zustand";

/** A kitchen timer started from a step (ADR-0016 rule 4). */
export interface CookTimer {
  /** `${recipeId}:${step}:${index}`: one timer per time in a step. */
  id: string;
  recipeId: string;
  /** The step it came from, counted from 1. */
  step: number;
  /** What it was started for, such as "15 min". */
  label: string;
  /** When it rings, in epoch milliseconds: right even after the tab slept. */
  endsAt: number;
  /** Set once it has rung, until the cook dismisses it. */
  done: boolean;
}

interface TimerState {
  timers: CookTimer[];
  start: (timer: Omit<CookTimer, "endsAt" | "done">, seconds: number) => void;
  /** Stops a running timer or clears a rung one. */
  remove: (id: string) => void;
  /** Marks every timer whose time has come; returns how many just rang. */
  ring: (now: number) => number;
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
        { ...timer, endsAt: Date.now() + seconds * 1000, done: false },
      ],
    }));
  },
  remove: (id) => {
    set(({ timers }) => ({ timers: timers.filter((timer) => timer.id !== id) }));
  },
  ring: (now) => {
    const due = get().timers.filter((timer) => !timer.done && timer.endsAt <= now);
    if (due.length === 0) return 0;
    const ids = new Set(due.map((timer) => timer.id));
    set(({ timers }) => ({
      timers: timers.map((timer) =>
        ids.has(timer.id) ? { ...timer, done: true } : timer,
      ),
    }));
    return due.length;
  },
}));
