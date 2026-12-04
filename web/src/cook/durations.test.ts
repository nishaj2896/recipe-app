import {
  findDurations,
  formatClock,
  formatSpan,
  spokenTime,
  type StepDuration,
  timerLabel,
} from "./durations";

const seconds = (step: string) =>
  findDurations(step).map((found) => [found.seconds, found.maxSeconds]);

test.each([
  ["Fry the onion for 5 minutes.", [[300, null]]],
  ["Simmer for 15 to 20 minutes, stirring often.", [[900, 1200]]],
  ["Bake for 25-30 min.", [[1500, 1800]]],
  [
    "Cook for 1 minute, then 30 seconds more.",
    [
      [60, null],
      [30, null],
    ],
  ],
  ["Roast for 1 and a half hours.", [[5400, null]]],
  ["Rest for 1½ hours.", [[5400, null]]],
  [
    "Chill for 2 hrs or 3 hrs.",
    [
      [7200, null],
      [10800, null],
    ],
  ],
  ["Stir for a minute.", [[60, null]]],
  ["Marinate for 4 to 6 hours.", [[14400, 21600]]],
  ["Leave for a few minutes, or overnight.", []],
  ["Add the cumin and 2 cups of water.", []],
  ["Cook for 6 and a half minutes.", [[390, null]]],
])("%s", (step, expected) => {
  expect(seconds(step)).toEqual(expected);
});

test("the text is kept as written, for the button", () => {
  expect(findDurations("Simmer for 15 to 20 minutes.")[0]?.text).toBe("15 to 20 minutes");
});

test("short spans and clocks", () => {
  expect(formatSpan(45)).toBe("45 sec");
  expect(formatSpan(900)).toBe("15 m");
  expect(formatSpan(5400)).toBe("1 h 30 m");
  expect(formatSpan(7200)).toBe("2 h");
  expect(formatClock(245)).toBe("4:05");
  expect(formatClock(3725)).toBe("1:02:05");
  expect(formatClock(0.2)).toBe("0:01");
  expect(formatClock(-3)).toBe("0:00");
});

test("a timer button names its time, and a range says where it starts", () => {
  const [single, range, hours] = findDurations(
    "Fry for 5 minutes, simmer for 15 to 20 minutes, then bake for 1 to 1½ hours.",
  );
  expect(timerLabel(single as StepDuration)).toBe("Start 5 m");
  expect(timerLabel(range as StepDuration)).toBe("Start 15 to 20 m, starts at 15");
  expect(timerLabel(hours as StepDuration)).toBe("Start 1 h to 1 h 30 m, starts at 1 h");
});

test("an ordinal 'a second' is not a time, and hours with minutes are one timer", () => {
  expect(seconds("Cover with a second toast and press for a minute.")).toEqual([
    [60, null],
  ]);
  expect(findDurations("Simmer very gently for 1 hour 30 minutes.")).toEqual([
    { text: "1 hour 30 minutes", seconds: 5400, maxSeconds: null },
  ]);
  expect(seconds("Bake for 1 hour and 15 minutes.")).toEqual([[4500, null]]);
  // Two separate times stay two timers.
  expect(seconds("Rest for 1 hour, then fry for 5 minutes.")).toEqual([
    [3600, null],
    [300, null],
  ]);
});

test("a seconds range reads like a minutes range", () => {
  const [range] = findDurations("Blend for 20 to 30 seconds.");
  expect(timerLabel(range as StepDuration)).toBe("Start 20 to 30 sec, starts at 20");
});

test("spokenTime says short times in words", () => {
  expect(spokenTime("Start 15 m")).toBe("Start 15 minutes");
  expect(spokenTime("1 h 30 m")).toBe("1 hour 30 minutes");
  expect(spokenTime("Start 1 m to 2 h, starts at 1 m")).toBe(
    "Start 1 minute to 2 hours, starts at 1 minute",
  );
  expect(spokenTime("45 sec")).toBe("45 seconds");
  expect(spokenTime("1 h+")).toBe("over 1 hour");
});
