import { wordDiff } from "./wordDiff";

describe("wordDiff", () => {
  it("marks only the changed words, as one highlight per run", () => {
    const result = wordDiff(
      "Peel and finely chop the carrots.",
      "Peel and coarsely grate the carrots.",
    );
    expect(result.old).toEqual([
      { text: "Peel and ", kind: "same" },
      { text: "finely chop", kind: "removed" },
      { text: " the carrots.", kind: "same" },
    ]);
    expect(result.new).toEqual([
      { text: "Peel and ", kind: "same" },
      { text: "coarsely grate", kind: "added" },
      { text: " the carrots.", kind: "same" },
    ]);
  });

  it("keeps identical texts whole", () => {
    expect(wordDiff("Stir well.", "Stir well.")).toEqual({
      old: [{ text: "Stir well.", kind: "same" }],
      new: [{ text: "Stir well.", kind: "same" }],
    });
  });

  it("shows an added or removed text as one piece", () => {
    expect(wordDiff("", "Serve hot.").new).toEqual([
      { text: "Serve hot.", kind: "added" },
    ]);
    expect(wordDiff("Serve hot.", "").old).toEqual([
      { text: "Serve hot.", kind: "removed" },
    ]);
  });

  it("gives up on word detail for very long texts", () => {
    const long = Array.from({ length: 500 }, (_, i) => `w${i}`).join(" ");
    const result = wordDiff(long, `${long} more`);
    expect(result.old).toEqual([{ text: long, kind: "removed" }]);
    expect(result.new).toEqual([{ text: `${long} more`, kind: "added" }]);
  });
});
