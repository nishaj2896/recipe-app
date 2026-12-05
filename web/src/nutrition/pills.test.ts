import { chosenPills, pillsFor } from "./pills";

const labels = (pills: { label: string; filled: boolean }[]) =>
  pills.map((pill) => `${pill.label}${pill.filled ? " (on)" : ""}`);

describe("pillsFor", () => {
  it("fills earned badges when no food rules are given, as in the sheet", () => {
    expect(labels(pillsFor({ badges: ["high-protein"], tags: ["Dairy-free"] }))).toEqual([
      "High protein (on)",
      "Dairy-free",
    ]);
  });

  it("fills only what the user chose, chosen first, before the cap", () => {
    const chosen = chosenPills({
      highProteinOnly: false,
      highFibreOnly: false,
      avoidAllergens: ["gluten"],
    });
    expect(
      labels(
        pillsFor({
          badges: ["high-protein", "high-fibre"],
          tags: ["Gluten-free *", "Dairy-free"],
          chosen,
          max: 3,
        }),
      ),
    ).toEqual(["Gluten-free * (on)", "High protein", "High fibre"]);
  });
});

describe("chosenPills", () => {
  it("names the badges and tags the food rules ask for", () => {
    expect([
      ...chosenPills({
        highProteinOnly: true,
        highFibreOnly: false,
        avoidAllergens: ["dairy", "soy"],
      }),
    ]).toEqual(["High protein", "Dairy-free"]);
  });
});

describe("without food rules", () => {
  it("fills only High badges; Source of badges and tags stay outlined", () => {
    expect(
      labels(
        pillsFor({ badges: ["high-protein", "source-of-fibre"], tags: ["Dairy-free"] }),
      ),
    ).toEqual(["High protein (on)", "Source of fibre", "Dairy-free"]);
  });
});
