/** A duration named in a step's text (ADR-0016 rule 4). */
export interface StepDuration {
  /** The words as written, such as "15 to 20 minutes". */
  text: string;
  /** Where the timer starts: the low end of a range. */
  seconds: number;
  /** The high end of a range, or null for a single time. */
  maxSeconds: number | null;
}

const UNIT_SECONDS: Record<string, number> = {
  second: 1,
  sec: 1,
  minute: 60,
  min: 60,
  hour: 3600,
  hr: 3600,
};

const FRACTIONS: Record<string, number> = { "½": 0.5, "¼": 0.25, "¾": 0.75 };

// "1", "1.5", "1½", "½", or "1 and a half".
const NUMBER = String.raw`(?:\d+(?:\.\d+)?[½¼¾]?|[½¼¾])(?: and a half)?`;
const UNIT = String.raw`(?:second|sec|minute|min|hour|hr)s?`;
const DURATION = new RegExp(
  String.raw`\b(?:(${NUMBER})(?:\s*(?:to|or|-|–)\s*(${NUMBER}))?|(an?))\s+(${UNIT})\b`,
  "gi",
);

function amount(text: string): number {
  const half = text.endsWith(" and a half") ? 0.5 : 0;
  const body = half ? text.slice(0, -" and a half".length) : text;
  const last = body.at(-1) ?? "";
  const fraction = FRACTIONS[last];
  if (fraction !== undefined) {
    const whole = body.slice(0, -1);
    return (whole ? Number(whole) : 0) + fraction + half;
  }
  return Number(body) + half;
}

function unitSeconds(unit: string): number {
  const singular = unit.toLowerCase().replace(/s$/, "");
  return UNIT_SECONDS[singular] ?? 60;
}

/**
 * Every duration in a step, in the order written: "5 minutes", "15 to 20
 * minutes", "1 and a half hours", "30 seconds", "a minute", "10 min". Vague
 * ones ("a few minutes", "overnight") are left alone: a timer needs a number.
 */
export function findDurations(step: string): StepDuration[] {
  const found: StepDuration[] = [];
  // Where the last hour ended, to join "1 hour 30 minutes" into one timer.
  let hourEnd = -1;
  for (const match of step.matchAll(DURATION)) {
    const [text, low, high, article, unit = ""] = match;
    const each = unitSeconds(unit);
    // "a second toast" is an ordinal, not a time: only "a minute" and
    // "an hour" take the article form.
    if (article && each === 1) continue;
    const start = article ? 1 : amount(low ?? "");
    const end = high ? amount(high) : null;
    const seconds = Math.round(start * each);
    if (seconds <= 0) continue;
    const previous = found.at(-1);
    const joins = /^\s*(?:and\s+)?$/.test(step.slice(hourEnd, match.index));
    if (
      previous &&
      each === 60 &&
      !high &&
      hourEnd >= 0 &&
      joins &&
      previous.maxSeconds === null
    ) {
      previous.text += step.slice(hourEnd, match.index) + text;
      previous.seconds += seconds;
      hourEnd = -1;
      continue;
    }
    hourEnd = each === 3600 && !high ? match.index + text.length : -1;
    found.push({
      text,
      seconds,
      maxSeconds: end !== null && end > start ? Math.round(end * each) : null,
    });
  }
  return found;
}

/** "15 m", "1 h 30 m", "45 sec": short, for a button. */
export function formatSpan(seconds: number): string {
  if (seconds < 60) return `${String(seconds)} sec`;
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.round((seconds % 3600) / 60);
  if (hours === 0) return `${String(minutes)} m`;
  return minutes === 0 ? `${String(hours)} h` : `${String(hours)} h ${String(minutes)} m`;
}

/** "4:05" or "1:02:05": what's left on a running timer. */
export function formatClock(seconds: number): string {
  const whole = Math.max(0, Math.ceil(seconds));
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = whole % 60;
  const two = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${String(h)}:${two(m)}:${two(s)}` : `${String(m)}:${two(s)}`;
}

/** "Start 15 m", or for a range "Start 15 to 20 m, starts at 15". */
export function timerLabel({ seconds, maxSeconds }: StepDuration): string {
  if (maxSeconds === null) return `Start ${formatSpan(seconds)}`;
  const low = formatSpan(seconds);
  const high = formatSpan(maxSeconds);
  // "15 to 20 m" when both ends are a number of the same unit.
  const lowUnit = /^\d+ (sec|m|h)$/.exec(low)?.[1];
  const sameUnit =
    lowUnit !== undefined && high.endsWith(` ${lowUnit}`) && /^\d+ \w+$/.test(high);
  const lowNumber = sameUnit ? low.split(" ")[0] : low;
  return `Start ${lowNumber} to ${high}, starts at ${lowNumber}`;
}

/**
 * A time written short ("15 m", "1 h 30 m", "45 sec") said in words, for
 * screen readers and the phone's voice, which read "15 m" as "15 metres".
 */
export function spokenTime(text: string): string {
  const word = (n: string, one: string) => `${n} ${one}${n === "1" ? "" : "s"}`;
  return text
    .replace(/\b(\d+) h\b(\+?)/g, (_, n: string, plus: string) =>
      plus ? `over ${word(n, "hour")}` : word(n, "hour"),
    )
    .replace(/\b(\d+) m\b/g, (_, n: string) => word(n, "minute"))
    .replace(/\b(\d+) sec\b/g, (_, n: string) => word(n, "second"));
}
