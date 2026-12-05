import {
  canStep,
  EDGE_GIVE,
  EDGE_MAX,
  edgeResist,
  endFace,
  needsMore,
  stepFor,
  stepped,
} from "./browse";

describe("stepFor", () => {
  it("swipe left goes to the next recipe and right goes back", () => {
    expect(stepFor("left")).toBe("next");
    expect(stepFor("right")).toBe("back");
  });
});

describe("stepped", () => {
  it("moves one recipe either way", () => {
    expect(stepped(3, "next", 10)).toBe(4);
    expect(stepped(3, "back", 10)).toBe(2);
  });
  it("can't go back from the first recipe", () => {
    expect(canStep("back", 0, 10)).toBe(false);
    expect(stepped(0, "back", 10)).toBe(0);
  });
  it("goes from the last recipe to the closing page, and no further", () => {
    expect(stepped(9, "next", 10)).toBe(10);
    expect(canStep("next", 10, 10)).toBe(false);
    expect(stepped(10, "next", 10)).toBe(10);
  });
  it("goes back from the closing page to the last recipe", () => {
    expect(stepped(10, "back", 10)).toBe(9);
  });
  it("loses no recipe over a walk forward and back", () => {
    let index = 0;
    for (let i = 0; i < 7; i++) index = stepped(index, "next", 10);
    for (let i = 0; i < 7; i++) index = stepped(index, "back", 10);
    expect(index).toBe(0);
  });
});

describe("edgeResist", () => {
  it("follows the finger where there is somewhere to go", () => {
    expect(edgeResist(120, true, true)).toBe(120);
    expect(edgeResist(-120, true, true)).toBe(-120);
  });
  it("gives a little, up to a cap, toward a missing recipe", () => {
    expect(edgeResist(40, false, true)).toBe(40 * EDGE_GIVE);
    expect(edgeResist(1000, false, true)).toBe(EDGE_MAX);
    expect(edgeResist(-1000, true, false)).toBe(-EDGE_MAX);
  });
  it("still lets the other way move freely", () => {
    expect(edgeResist(-120, false, true)).toBe(-120);
  });
});

describe("needsMore", () => {
  it("asks for more when few recipes are left ahead", () => {
    expect(needsMore(17, 20, 3)).toBe(true);
    expect(needsMore(10, 20, 3)).toBe(false);
  });
});
describe("endFace", () => {
  it("is the closing page once the deal is all in", () => {
    expect(endFace({ hasNextPage: false, failed: false })).toBe("closing");
  });
  it("is a spinner while the next page is on its way", () => {
    expect(endFace({ hasNextPage: true, failed: false })).toBe("loading");
  });
  it("says what went wrong when the next page failed, all in or not", () => {
    expect(endFace({ hasNextPage: true, failed: true })).toBe("error");
    expect(endFace({ hasNextPage: false, failed: true })).toBe("error");
  });
});
