import { describe, expect, it } from "vitest";

import { describeConflict, describePlaces, outOfDate, stepConflicts } from "./carryModel";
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
        both: ["steps.5", "serves", "steps.7", "steps.8"],
        conflicts: [
          { places: ["steps.5"], published: ["Cover and cook."] },
          { places: ["serves"], published: 3 },
          { places: ["steps.7", "steps.8"], published: ["Serve."] },
        ],
        checked: false,
      },
    } as unknown as Draft;
    expect([...stepConflicts(draft)]).toEqual([[5, "Cover and cook."]]);
    expect(outOfDate(draft)).toBe(false);
    expect(outOfDate({ based_on: 2, published_version: 4 })).toBe(true);
  });
});

describe("a conflict", () => {
  it("says what the published version has there", () => {
    expect(describeConflict({ places: ["serves"], published: 3 }, 4)).toBe(
      "Serves: v4 has 3",
    );
    expect(
      describeConflict(
        {
          places: ["ingredients.2"],
          published: [{ id: "salt", amount: 4, unit: "g" }],
        },
        4,
        { salt: "Salt" },
      ),
    ).toBe("Ingredient 2: v4 has Salt 4 g");
    expect(describeConflict({ places: ["steps.3"], published: [] }, 4)).toBe(
      "Step 3: v4 has nothing",
    );
  });
});
