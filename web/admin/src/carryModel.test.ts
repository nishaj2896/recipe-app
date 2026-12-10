import { describe, expect, it } from "vitest";

import { bothChangedSteps, describePlaces, outOfDate } from "./carryModel";
import type { Draft } from "./types";

describe("describePlaces", () => {
  it("groups list items and names fields", () => {
    expect(describePlaces(["steps.1", "cook_minutes", "steps.4", "steps.6"])).toEqual([
      "Steps 1, 4 and 6",
      "Cook time",
    ]);
    expect(describePlaces(["steps.5"])).toEqual(["Step 5"]);
    expect(describePlaces(["ingredients", "image", "plan_ahead"])).toEqual([
      "Ingredients",
      "Photo",
      "Plan ahead",
    ]);
    expect(describePlaces(["also_known_as.2", "some_field"])).toEqual([
      "Other name 2",
      "Some field",
    ]);
  });
});

describe("a carried draft", () => {
  it("knows which steps both sides changed and when it is behind", () => {
    const draft = {
      based_on: 4,
      published_version: 4,
      carried: {
        from_version: 3,
        onto: 4,
        mine: [],
        theirs: [],
        both: ["steps.5", "serves"],
      },
    } as unknown as Draft;
    expect([...bothChangedSteps(draft)]).toEqual([5]);
    expect(outOfDate(draft)).toBe(false);
    expect(outOfDate({ based_on: 2, published_version: 4 })).toBe(true);
  });
});
