import { fireEvent, render, screen, within } from "@testing-library/react";

import { useDevice } from "../store/device";
import { recipe } from "../test/api";
import { RecipeFace } from "./RecipeFace";

const categories = new Map<string, string>();
const BOWL = 'use[href="#art-bowl"]';

test("a card with a long wait says to plan ahead", () => {
  const card = {
    ...recipe(1, "Idli", ["rice"]),
    plan_ahead: { wait_minutes: 840, note: "soak and ferment overnight" },
  };
  render(<RecipeFace card={card} categories={categories} />);

  expect(screen.getByText(/Plan ahead: soak and ferment overnight/)).toBeInTheDocument();
});

test("a card without a wait shows no plan ahead chip", () => {
  render(<RecipeFace card={recipe(1, "Idli", ["rice"])} categories={categories} />);

  expect(screen.getByText("Idli")).toBeInTheDocument();
  expect(screen.queryByText(/Plan ahead/)).toBeNull();
});

const photo = {
  url: "/dishes/x.webp?v=0123456789ab",
  alt: "Idli on a plate",
  sizes: [{ width: 800, url: "/dishes/x.webp?v=0123456789ab" }],
};

const hosted = {
  url: "https://images.stovekin.app/dishes/x/0123456789ab/800.webp",
  alt: "Idli on a plate",
  sizes: [
    { width: 400, url: "https://images.stovekin.app/dishes/x/0123456789ab/400.webp" },
    { width: 800, url: "https://images.stovekin.app/dishes/x/0123456789ab/800.webp" },
  ],
};

test("a card with a photo shows it in place of the drawn bowl, under the garnish", () => {
  const card = { ...recipe(1, "Idli", ["rice"]), image: photo };
  render(<RecipeFace card={card} categories={categories} />);

  const image = screen.getByRole("img", { name: "Idli on a plate" });
  expect(image).toHaveAttribute("src", photo.url);
  expect(image).toHaveAttribute("draggable", "false");
  expect(document.querySelector(BOWL)).toBeNull();
  expect(screen.getByRole("img", { name: /% match/ })).toBeInTheDocument();
});

test("before the photos move, a card's photo is one file with no srcset", () => {
  const card = { ...recipe(1, "Idli", ["rice"]), image: photo };
  render(<RecipeFace card={card} categories={categories} />);

  const image = screen.getByRole("img", { name: "Idli on a plate" });
  expect(image).not.toHaveAttribute("srcset");
});

test("a hosted photo offers every size, so the browser picks the one for the card", () => {
  const card = { ...recipe(1, "Idli", ["rice"]), image: hosted };
  render(<RecipeFace card={card} categories={categories} />);

  const image = screen.getByRole("img", { name: "Idli on a plate" });
  expect(image).toHaveAttribute("src", hosted.url);
  expect(image).toHaveAttribute(
    "srcset",
    "https://images.stovekin.app/dishes/x/0123456789ab/400.webp 400w, " +
      "https://images.stovekin.app/dishes/x/0123456789ab/800.webp 800w",
  );
  expect(image).toHaveAttribute("sizes", "250px");
});

test("the drawn bowl stands in when a card's photo doesn't load", () => {
  const card = { ...recipe(1, "Idli", ["rice"]), image: photo };
  render(<RecipeFace card={card} categories={categories} />);

  fireEvent.error(screen.getByRole("img", { name: "Idli on a plate" }));

  expect(screen.queryByRole("img", { name: "Idli on a plate" })).toBeNull();
  expect(document.querySelector(BOWL)).not.toBeNull();
});

test("a card without a photo keeps the drawn bowl", () => {
  render(<RecipeFace card={recipe(1, "Idli", ["rice"])} categories={categories} />);

  expect(screen.queryByRole("img", { name: "Idli on a plate" })).toBeNull();
  expect(document.querySelector(BOWL)).not.toBeNull();
});

const fed = {
  ...recipe(1, "Rajma", ["kidney-beans"]),
  nutrition: {
    kcal: 385,
    protein_g: 24,
    fibre_g: 8,
    badges: ["high-protein" as const, "source-of-fibre" as const],
  },
};

test("a card shows time, calories, protein and fibre, and only its High badges", () => {
  useDevice.setState({ showCalories: true });
  render(<RecipeFace card={fed} categories={categories} />);

  expect(screen.getByText("30 m · 385 kcal · 24 g protein · 8 g fibre")).toBeVisible();
  const badges = screen.getByRole("list", { name: "Recipe badges" });
  expect(badges).toHaveTextContent("High protein");
  expect(badges).not.toHaveTextContent("Source of fibre");
});

test("with calories turned off the card keeps protein and fibre", () => {
  useDevice.setState({ showCalories: false });
  render(<RecipeFace card={fed} categories={categories} />);

  expect(screen.getByText("30 m · 24 g protein · 8 g fibre")).toBeVisible();
  expect(screen.queryByText(/kcal/)).toBeNull();
});

test("a card without nutrition shows just its time, and only free-from tags", () => {
  render(<RecipeFace card={recipe(1, "Idli", ["rice"])} categories={categories} />);

  expect(screen.getByText("30 m")).toBeVisible();
  const badges = screen.getByRole("list", { name: "Recipe badges" });
  expect(
    within(badges)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Gluten-free", "Dairy-free"]);
});

test("a card leaves off Gluten-free when the recipe uses hing", () => {
  const card = recipe(1, "Dal tadka", ["toor-dal"]);
  render(
    <RecipeFace
      card={{ ...card, assumed_staples: [{ id: "asafoetida", name: "Asafoetida" }] }}
      categories={categories}
    />,
  );

  const badges = screen.getByRole("list", { name: "Recipe badges" });
  expect(within(badges).getByText("Dairy-free")).toBeVisible();
  expect(within(badges).queryByText("Gluten-free")).toBeNull();
});

test("the pills you chose in food rules are filled and come first", () => {
  useDevice.setState({ highProteinOnly: true, avoidAllergens: ["gluten"] });
  render(<RecipeFace card={fed} categories={categories} />);

  const items = within(screen.getByRole("list", { name: "Recipe badges" })).getAllByRole(
    "listitem",
  );
  expect(
    items.map((item) => [item.textContent, item.hasAttribute("data-filled")]),
  ).toEqual([
    ["High protein", true],
    ["Gluten-free", true],
    ["Dairy-free", false],
  ]);
  expect(items[0]).toHaveAccessibleName("High protein, your choice");
  useDevice.setState({ highProteinOnly: false, avoidAllergens: [] });
});
