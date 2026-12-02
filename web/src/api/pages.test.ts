import { pagesOf } from "./queries";

test("splits ids into pages, in order", () => {
  expect(pagesOf([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]]);
  expect(pagesOf([], 50)).toEqual([]);
  expect(
    pagesOf(
      Array.from({ length: 50 }, (_, i) => i),
      50,
    ),
  ).toHaveLength(1);
  expect(
    pagesOf(
      Array.from({ length: 51 }, (_, i) => i),
      50,
    ),
  ).toHaveLength(2);
});
