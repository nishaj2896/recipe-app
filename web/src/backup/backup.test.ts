import {
  backupFileName,
  type BackupData,
  describeMerge,
  makeBackup,
  mergeBackup,
  parseBackup,
} from "./backup";

const known = {
  ingredients: new Set(["paneer", "potato", "spinach", "peanut"]),
  staples: new Set(["salt", "onion"]),
};

const empty: BackupData = {
  pantry: [],
  outOfStaples: [],
  saved: [],
  hidden: [],
  diet: null,
  jain: false,
  avoidAllergens: [],
  avoidIngredients: [],
  noOnionGarlic: false,
  halal: false,
};

const file = (data: unknown, extra: object = {}) =>
  JSON.stringify({
    format: "recipe-app-backup",
    version: 1,
    exported_at: "2026-12-02T10:00:00Z",
    data,
    ...extra,
  });

test("a backup round-trips, in the documented shape", () => {
  const device = {
    ...empty,
    pantry: ["paneer"],
    saved: ["r1"],
    diet: "vegetarian" as const,
  };
  const backup = makeBackup(device, new Date("2026-12-02T10:00:00.123Z"));
  expect(backup).toEqual({
    format: "recipe-app-backup",
    version: 1,
    exported_at: "2026-12-02T10:00:00Z",
    data: device,
  });
  expect(parseBackup(JSON.stringify(backup), known)).toEqual({ ok: true, data: device });
  expect(backupFileName(new Date(2026, 11, 2, 23, 30))).toBe(
    "recipe-app-backup-2026-12-02.json",
  );
});

test("a file that isn't a backup, from a newer app, or damaged is refused plainly", () => {
  expect(parseBackup("not json", known)).toEqual({
    ok: false,
    reason: "This file isn't a backup from this app.",
  });
  expect(parseBackup(JSON.stringify({ format: "other" }), known).ok).toBe(false);
  expect(parseBackup(file(empty, { version: 2 }), known)).toEqual({
    ok: false,
    reason:
      "This backup is from a newer version of the app. Update the app, then try again.",
  });
  for (const broken of [
    { ...empty, pantry: "paneer" },
    { ...empty, saved: [1] },
    { ...empty, diet: "keto" },
    { ...empty, jain: "yes" },
    { ...empty, avoidAllergens: ["glitter"] },
    null,
  ])
    expect(parseBackup(file(broken), known)).toEqual({
      ok: false,
      reason: "This backup is damaged, so nothing was restored.",
    });
});

test("unknown ingredient ids are dropped, recipe ids kept, and an id is never in both lists", () => {
  const parsed = parseBackup(
    file({
      ...empty,
      pantry: ["paneer", "unicorn", "paneer"],
      outOfStaples: ["salt", "paneer"],
      saved: ["r1", "gone-recipe"],
      hidden: ["r1", "r2"],
      avoidIngredients: ["peanut", "dragonfruit"],
    }),
    known,
  );
  expect(parsed).toEqual({
    ok: true,
    data: {
      ...empty,
      pantry: ["paneer"],
      outOfStaples: ["salt"],
      saved: ["r1", "gone-recipe"],
      hidden: ["r2"],
      avoidIngredients: ["peanut"],
    },
  });
});

test("restore merges: the device first, saved beats hidden, the stricter rules win", () => {
  const device: BackupData = {
    ...empty,
    pantry: ["potato"],
    saved: ["r1"],
    hidden: ["r2", "r3"],
    diet: "egg",
    avoidAllergens: ["peanuts"],
  };
  const backup: BackupData = {
    ...empty,
    pantry: ["paneer", "potato"],
    saved: ["r2", "r4"],
    hidden: ["r1", "r5"],
    diet: "vegetarian",
    jain: true,
    avoidAllergens: ["sesame", "peanuts"],
  };
  const merged = mergeBackup(device, backup);
  expect(merged).toEqual({
    ...empty,
    pantry: ["potato", "paneer"],
    saved: ["r1", "r2", "r4"],
    // r2 was hidden here but saved in the backup: saved wins. r1 likewise.
    hidden: ["r5", "r3"],
    diet: "vegetarian",
    jain: true,
    avoidAllergens: ["peanuts", "sesame"],
  });
  expect(describeMerge(device, merged)).toBe(
    "Adds 1 pantry item, 2 saved recipes, 1 allergy, a stricter diet and Jain.",
  );
  // A looser diet in the backup never loosens the device's.
  expect(mergeBackup({ ...empty, diet: "vegan" }, { ...empty, diet: null }).diet).toBe(
    "vegan",
  );
  expect(mergeBackup(empty, { ...empty, diet: "egg" }).diet).toBe("egg");
});

test("hidden keeps its newest 200, and a restore that adds nothing says so", () => {
  const many = Array.from({ length: 150 }, (_, i) => `h${String(i)}`);
  const more = Array.from({ length: 150 }, (_, i) => `k${String(i)}`);
  const merged = mergeBackup({ ...empty, hidden: many }, { ...empty, hidden: more });
  expect(merged.hidden).toHaveLength(200);
  // The device's own skips are the newest, so they all survive the cap.
  expect(merged.hidden.slice(-150)).toEqual(many);
  expect(merged.hidden[0]).toBe("k100");
  expect(describeMerge(empty, mergeBackup(empty, empty))).toBeNull();
});

test("No onion, garlic is backed up, read as off from older files, and restored", () => {
  const backup = makeBackup({ ...empty, noOnionGarlic: true }, new Date());
  expect(backup.data.noOnionGarlic).toBe(true);

  // A file written before the rule existed has no field: it reads as off.
  const before: BackupData = {
    pantry: [],
    outOfStaples: [],
    saved: [],
    hidden: [],
    diet: null,
    jain: false,
    avoidAllergens: [],
    avoidIngredients: [],
  };
  expect(parseBackup(file(before), known)).toEqual({ ok: true, data: empty });
  expect(parseBackup(file({ ...empty, noOnionGarlic: "yes" }), known).ok).toBe(false);

  const parsed = parseBackup(JSON.stringify(backup), known);
  if (!parsed.ok) throw new Error(parsed.reason);
  const merged = mergeBackup({ ...empty, noOnionGarlic: false }, parsed.data);
  expect(merged.noOnionGarlic).toBe(true);
  expect(describeMerge({ ...empty, noOnionGarlic: false }, merged)).toBe(
    "Adds No onion, garlic.",
  );
  // Restore never turns a rule off.
  expect(mergeBackup({ ...empty, noOnionGarlic: true }, before).noOnionGarlic).toBe(true);
});

test("Halal is backed up, read as off from older files, and restored", () => {
  const backup = makeBackup({ ...empty, halal: true }, new Date());
  expect(backup.data.halal).toBe(true);

  const before: BackupData = { ...empty };
  delete before.halal;
  expect(parseBackup(file(before), known)).toEqual({ ok: true, data: empty });
  expect(parseBackup(file({ ...empty, halal: "yes" }), known).ok).toBe(false);

  const parsed = parseBackup(JSON.stringify(backup), known);
  if (!parsed.ok) throw new Error(parsed.reason);
  const merged = mergeBackup(empty, parsed.data);
  expect(merged.halal).toBe(true);
  expect(describeMerge(empty, merged)).toBe("Adds Halal.");
  // Restore never turns a rule off.
  expect(mergeBackup({ ...empty, halal: true }, before).halal).toBe(true);
});
