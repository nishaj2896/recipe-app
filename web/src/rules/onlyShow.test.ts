import { onlyRuleName } from "./onlyShow";

const off = {
  highProteinOnly: false,
  highFibreOnly: false,
  ironRichOnly: false,
  lighterCarbsOnly: false,
};

describe("onlyRuleName", () => {
  it("names one rule", () => {
    expect(onlyRuleName({ ...off, highProteinOnly: true })).toBe("High protein only");
    expect(onlyRuleName({ ...off, lighterCarbsOnly: true })).toBe(
      "Lighter on carbs only",
    );
  });
  it("names two with and", () => {
    expect(onlyRuleName({ ...off, highProteinOnly: true, highFibreOnly: true })).toBe(
      "High protein and High fibre only",
    );
  });
  it("lists three or more", () => {
    expect(
      onlyRuleName({
        ...off,
        highProteinOnly: true,
        ironRichOnly: true,
        lighterCarbsOnly: true,
      }),
    ).toBe("High protein, Iron-rich and Lighter on carbs only");
  });
  it("is null with none on", () => {
    expect(onlyRuleName(off)).toBeNull();
  });
});
