import { amount, cuisineName, ingredientLine, photoUrl } from "./format";

describe("format", () => {
  it("writes kitchen fractions", () => {
    expect(amount(0.25)).toBe("¼");
    expect(amount(1.5)).toBe("1½");
    expect(amount(2)).toBe("2");
    expect(amount(0.2)).toBe("0.2");
    expect(amount(undefined)).toBe("");
  });

  it("uses the app's cuisine labels", () => {
    expect(cuisineName("south-indian")).toBe("South Indian");
    expect(cuisineName("something-new")).toBe("Something new");
    expect(cuisineName(null)).toBe("");
  });

  it("reads an ingredient line with its catalog name", () => {
    expect(
      ingredientLine(
        { id: "coconut", amount: 0.25, unit: "cup", note: "grated" },
        { coconut: "Coconut" },
      ),
    ).toEqual({ name: "Coconut", measure: "¼ cup, grated" });
    expect(ingredientLine({ id: "sea-salt", to_taste: true }, {})).toEqual({
      name: "Sea salt",
      measure: "to taste",
    });
  });

  it("links the public 400 px photo, escaped", () => {
    expect(photoUrl("abc", "0123")).toBe(
      "https://images.stovekin.app/dishes/abc/0123/400.webp",
    );
    expect(photoUrl("abc", null)).toBeNull();
  });
});
