import { expect, test } from "vitest";

import { micDevice, micHelp } from "./micHelp";

const IPHONE =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const IPAD_AS_MAC =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15";
const PIXEL =
  "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";

test("tells the kind of device apart", () => {
  expect(micDevice(IPHONE, 5, false)).toBe("ios-safari");
  expect(micDevice(IPHONE, 5, true)).toBe("ios-home");
  expect(micDevice(IPAD_AS_MAC, 5, false)).toBe("ios-safari");
  expect(micDevice(IPAD_AS_MAC, 0, false)).toBe("other");
  expect(micDevice(PIXEL, 5, false)).toBe("android");
  expect(micDevice(PIXEL, 5, true)).toBe("android-home");
});

test("a denied mic on an iPhone points to Safari's Website Settings", () => {
  expect(micHelp("denied", "ios-safari")).toMatch(
    /menu button .*\(aA on older iPhones\).*Website Settings.*Allow/,
  );
  // iPhones also say "not-allowed" when Dictation is off.
  expect(micHelp("denied", "ios-safari")).toMatch(/Dictation/);
});

test("speech that's off on an iPhone points to Dictation, or to Safari from the home screen", () => {
  expect(micHelp("unavailable", "ios-safari")).toMatch(/Enable Dictation/);
  expect(micHelp("unavailable", "ios-home")).toMatch(
    /speak in Safari .*keeps its own pantry/,
  );
});

test("a missing or busy mic says so", () => {
  expect(micHelp("no-mic", "android")).toMatch(/Another app may be using it/);
});

test("Android and other browsers get their own steps, and every message offers typing", () => {
  expect(micHelp("denied", "android")).toMatch(/Permissions/);
  expect(micHelp("denied", "android-home")).toMatch(/Chrome.*Site settings/);
  for (const device of [
    "ios-safari",
    "ios-home",
    "android",
    "android-home",
    "other",
  ] as const) {
    for (const reason of ["denied", "unavailable", "no-mic"] as const) {
      expect(micHelp(reason, device)).toMatch(/type instead\.$/);
    }
  }
});
