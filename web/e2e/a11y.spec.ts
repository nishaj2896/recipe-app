import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { fillPantry, openMood, openPantry, topCardName } from "./app";

// ADR-0006 rule 10: axe checks each screen and sheet against WCAG 2.2 AA.
async function expectAccessible(page: Page, screen: string) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  const found = violations.map((violation) => ({
    screen,
    rule: violation.id,
    help: violation.help,
    nodes: violation.nodes.map(
      (node) => `${node.target.join(" ")}: ${node.failureSummary ?? ""}`,
    ),
  }));
  expect(found).toEqual([]);
}

for (const colorScheme of ["dark", "light"] as const) {
  test.describe(`${colorScheme} theme`, () => {
    // Reduced motion settles every screen at once, so nothing is checked mid-fade.
    test.use({ colorScheme, reducedMotion: "reduce" });

    test("empty screens", async ({ page }) => {
      await page.goto("/");
      await expect(page.getByRole("heading", { name: "Your food rules" })).toBeVisible();
      await expectAccessible(page, "food rules, first visit");

      await openPantry(page);
      await expectAccessible(page, "pantry, empty");

      await page.goto("/deck");
      await expect(
        page.getByRole("heading", { name: "Your pantry is empty" }),
      ).toBeVisible();
      await expectAccessible(page, "deck, empty pantry");

      await page.goto("/saved");
      await expect(page.getByRole("heading", { name: "Your cookbook" })).toBeVisible();
      await expectAccessible(page, "cookbook, empty");
    });

    test("pantry and its sheets", async ({ page }) => {
      await fillPantry(page);
      await expectAccessible(page, "pantry");

      await page.getByRole("button", { name: /^Your pantry:/ }).click();
      await expect(page.getByRole("dialog", { name: "Your pantry" })).toBeVisible();
      await expectAccessible(page, "pantry sheet");
      await page.getByRole("button", { name: "Done" }).click();

      await page
        .getByRole("region", { name: "Staples" })
        .getByRole("button", { name: "Edit" })
        .click();
      await expect(page.getByRole("dialog", { name: "Staples you have" })).toBeVisible();
      await expectAccessible(page, "staples sheet");
    });

    test("food rules with picks made", async ({ page }) => {
      await openPantry(page);
      await page.getByRole("link", { name: "Your food rules" }).click();
      await page.getByRole("radio", { name: /^Jain/ }).check();
      await page.getByRole("button", { name: /^Gluten-free/ }).click();
      await page.getByRole("button", { name: /^\d+ more/ }).click();
      await page.getByRole("button", { name: "Sesame", exact: true }).click();
      await page.getByRole("switch", { name: /^Lighter on carbs/ }).check();
      await page.getByRole("button", { name: "+ Search any ingredient" }).click();
      await page
        .getByRole("searchbox", { name: "Search an ingredient to avoid" })
        .fill("coconut");
      await page
        .getByRole("button", { name: /^Avoid / })
        .first()
        .click();
      await expectAccessible(page, "food rules, filled in");
    });

    test("search, in the pantry box and on its own screen", async ({ page }) => {
      await openPantry(page);
      await page
        .getByRole("searchbox", { name: "Search recipes or ingredients" })
        .fill("paneer");
      const recipes = page.getByRole("region", { name: "Recipes" });
      await expect(recipes.getByRole("link").first()).toBeVisible();
      await expectAccessible(page, "pantry with recipe results");

      await recipes.getByRole("link", { name: /^See all/ }).click();
      await expect(
        page.getByRole("heading", { level: 2, name: /^\d+ recipes$/ }),
      ).toBeVisible();
      await expectAccessible(page, "search screen");
    });

    test("mood screen, deck, its sheets, the recap and the cookbook", async ({
      page,
    }) => {
      // The pantry matches a few hundred recipes, all browsed to the end.
      test.slow();
      await fillPantry(page);
      await openMood(page);
      await page.getByRole("button", { name: "Mains" }).click();
      await page.getByRole("button", { name: /Fine-tune/ }).click();
      await page.getByRole("button", { name: "Comforting" }).click();
      await expectAccessible(page, "mood screen");
      await page.getByRole("button", { name: "Show me everything" }).click();
      await expect(page.getByText("Cooking up ideas")).toHaveCount(0);
      await expect(page.getByRole("article")).toBeVisible();
      await expectAccessible(page, "deck");

      const name = await topCardName(page);
      await page.getByRole("button", { name: `About ${name}`, exact: true }).click();
      await expect(page.getByRole("dialog").getByRole("heading", { name })).toBeVisible();
      await expectAccessible(page, "recipe sheet");
      await page.getByRole("button", { name: "Done" }).click();

      // Save three with the heart, moving on with the button each time.
      for (let seen = 0; seen < 3; seen++) {
        const current = await topCardName(page);
        await page.getByRole("button", { name: `Save ${current}`, exact: true }).click();
        await page.getByRole("button", { name: "Next recipe" }).click();
        await expect(
          page.getByRole("article", { name: current, exact: true }),
        ).toHaveCount(0);
      }
      // Then the right arrow key runs through the rest to the closing page,
      // waiting whenever the next page of recipes is still on its way.
      const closing = page.getByRole("heading", { name: "That's every match for now" });
      // Every hundredth is saved too: the later matches lack more, so the
      // closing page has a shopping list to check.
      for (let pressed = 0; !(await closing.isVisible());) {
        if ((await page.getByRole("article").count()) > 0) {
          if (++pressed % 100 === 0) {
            const current = await topCardName(page);
            await page
              .getByRole("button", { name: `Save ${current}`, exact: true })
              .click();
          }
          await page.keyboard.press("ArrowRight");
        } else {
          await page.waitForTimeout(100);
        }
      }
      await expect(
        page.getByRole("heading", { name: "Shopping list from your saves" }),
      ).toBeVisible();
      await expectAccessible(page, "recap");

      await page.getByRole("link", { name: /Open your cookbook/ }).click();
      await expect(page.getByRole("heading", { name: "Your cookbook" })).toBeVisible();
      await expectAccessible(page, "cookbook");

      await page.getByRole("list").getByRole("link").first().click();
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expectAccessible(page, "recipe page");

      await page.getByRole("button", { name: "Start cooking" }).click();
      await expect(page.getByRole("heading", { name: "Get ready" })).toBeVisible();
      await expectAccessible(page, "cook mode, get ready");
      await page.getByRole("button", { name: "Start" }).click();
      await expect(page.getByRole("heading", { name: /^Step 1 of \d+$/ })).toBeVisible();
      await expectAccessible(page, "cook mode, step");
    });
  });
}
