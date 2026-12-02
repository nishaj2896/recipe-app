import { servingsParam } from "./servings";

test.each([
  ["?serves=4", 4],
  ["?serves=1", 1],
  ["?serves=12", 12],
  ["", null],
  ["?serves=0", null],
  ["?serves=13", null],
  ["?serves=2.5", null],
  ["?serves=-3", null],
  ["?serves=abc", null],
  ["?serves=", null],
])("%s gives %s", (query, servings) => {
  expect(servingsParam(new URLSearchParams(query))).toBe(servings);
});
