import { DECK } from "../test/api";
import { dealMessage, describeCard, saveMessage, stepMessage } from "./announce";

const [matar, aloo] = DECK as [(typeof DECK)[0], (typeof DECK)[0]];

test("a card is described by its name, match and what's missing", () => {
  expect(describeCard(aloo)).toMatch(
    /^Aloo Gobi, \d+% match, missing cauliflower, cream$/,
  );
  expect(describeCard({ ...aloo, match_percentage: null })).toContain("pantry basics");
  expect(describeCard({ ...aloo, missing_ingredients: [] })).toContain("nothing missing");
});

test("a deal names how many cards and the first one", () => {
  expect(dealMessage([matar, aloo])).toBe(
    `Your deck has 2 recipes. First: ${describeCard(matar)}.`,
  );
  expect(dealMessage([aloo])).toBe(
    `Your deck has 1 recipe. First: ${describeCard(aloo)}.`,
  );
  expect(dealMessage([])).toBe("");
});

test("a step names the recipe's number, or what comes after the last one", () => {
  expect(stepMessage(aloo, 1, "unused")).toBe(`No. 2: ${describeCard(aloo)}.`);
  expect(stepMessage(undefined, 3, "That's every match for now.")).toBe(
    "That's every match for now.",
  );
});

test("the heart names the save and the unsave", () => {
  expect(saveMessage(matar, true)).toBe("Saved Matar Paneer to your cookbook.");
  expect(saveMessage(matar, false)).toBe("Removed Matar Paneer from your cookbook.");
});
