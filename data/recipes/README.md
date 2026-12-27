# Recipe files

> **Frozen.** Recipes live in the database (ADR-0028 phase 3a). Change a recipe in the admin (admin.stovekin.app); change a photo with `scripts/photos.py apply`. These files no longer reach production, and a test fails any change to them. What is published is in the private mirror, `stovekin-recipes`. Phase 4 removes them from this repository.

Every `*.toml` file here holds recipes for the app, read in name order (ADR-0008 rules 2 and 3). The files are in canonical form (ADR-0028, phase 0): exactly what `uv run python scripts/format_data.py` writes, with a fixed key order, one layout and no hand-written comments. A test fails when a file isn't, so run the script after editing a file by hand. The comment after each `pairs_with` list names the recipes it points at; the script writes it.

These notes used to sit at the top of each file.

## Rules for every file

- Recipe ids are published: never change or reuse one (ADR-0001).
- Prep and cook time count hands-on work only. Waiting such as soaking, sprouting, fermenting, marinating, resting, chilling or freezing is left out (ADR-0003 rule 10); a long wait goes in `plan_ahead` (ADR-0009).
- Steps never state an amount: the screen scales the ingredient amounts, and the steps don't.

## What each file holds

### `african-and-caribbean.toml`: African and Caribbean

### `american-and-british.toml`: American and British

### `balanced-carbs.toml`: Balanced carbs

Balanced-carbs dishes: every one is shown by the "Lighter on carbs" food rule (under 30 g of carbohydrate a serving) and is at least a source of protein (ADR-0020). They are built on vegetables, pulses, paneer, tofu, eggs, meat or fish, with starch only in small, measured amounts, little added sugar, and mains of at least 250 kcal a serving counting the cooking oil.

### `breakfast-brunch-and-baking.toml`: Breakfast, brunch and baking

### `central-and-eastern-europe.toml`: Central and Eastern Europe

### `chinese.toml`: Chinese

### `classic-bakes-and-mains.toml`: Classic bakes and mains

### `east-and-northeast-indian.toml`: East and Northeast Indian

### `everyday-indian-eggs-quick-meals-and-drinks.toml`: Everyday Indian: eggs, quick meals and drinks

### `french.toml`: French

### `global-bakes-and-desserts.toml`: Classic global bakes, breads and desserts

### `high-protein.toml`: High protein

High-protein dishes: every one earns the High protein badge (ADR-0020 rules 6 and 7). A seed test checks every recipe here.

### `indo-chinese.toml`: Indo-Chinese

### `iron-rich.toml`: Iron rich

Iron-rich dishes: each serving has at least 4.2 mg of iron (30% of the 14 mg reference intake) and at least 1 mg per 100 kcal, from the iron_mg values in data/nutrients.v1.toml (ADR-0020 rule 9). A seed test checks every recipe here. The app doesn't show iron.

### `italian.toml`: Italian

### `jain.toml`: Jain

Jain dishes: every one is vegetarian or vegan and uses only ingredients without jain = false, so the app marks it Jain (ADR-0012 rule 2).

### `japanese-and-korean.toml`: Japanese and Korean

### `kashmiri-and-himalayan.toml`: Kashmiri and Himalayan

### `kids-tiffin.toml`: Kids tiffin

Kids' tiffin dishes: packed in the morning and eaten 3 to 5 hours later, cold or at room temperature, by a child aged about 4 to 12. Every recipe here is nut-free and mild (no green or dried chillies, at most 0.25 tsp chilli powder), has no fish or seafood, holds its shape without gravy, uses at most 1 tbsp of sweetener per serving, and ends with a packing step. The app has no tiffin label yet.

### `mediterranean-and-greek.toml`: Mediterranean and Greek

### `mexican-and-latin-american.toml`: Mexican and Latin American

### `middle-eastern-and-north-african.toml`: Middle Eastern and North African

### `modern-and-lighter.toml`: Modern and lighter

### `more-breakfasts-soups-salads-and-sides.toml`: Classic breakfasts, soups, salads and sides

### `more-from-china-japan-and-korea.toml`: More from China, Japan and Korea

### `more-from-italy-spain-and-portugal.toml`: More from Italy, Spain and Portugal

### `more-from-the-middle-east-and-the-americas.toml`: More from the Middle East and the Americas

### `more-world-mains.toml`: Classic world and weeknight mains

### `mughlai-and-hyderabadi.toml`: Mughlai and Hyderabadi

### `no-onion-no-garlic.toml`: No onion no garlic

Dishes made without onion, garlic or potato that are not Jain, because they use yeast-leavened bread, sprouted pulses or sago, which is made from cassava root (ADR-0012 rule 2). Vegetarian or vegan: the diet comes from the ingredients.

### `north-indian-breads-and-rice.toml`: North Indian: breads and rice

### `north-indian-curries-and-gravies.toml`: North Indian: curries and gravies

### `north-indian-more-home-cooking.toml`: North Indian: more home cooking

### `north-indian-sides-sweets-and-drinks.toml`: North Indian: sides, sweets and drinks

### `north-indian-tandoor-kebabs-and-snacks.toml`: North Indian: tandoor, kebabs and snacks

### `office-tiffin.toml`: Office tiffin

Office tiffin dishes: packed in the morning and eaten at a desk 4 to 6 hours later, cold, at room temperature or warmed in an office microwave, by an adult. Every recipe here is a full meal of about 400 to 650 kcal per serving with a source of protein, has no fish or seafood, no bones and no whole spices left in, keeps mayonnaise, cream, raw-egg dressings and raw curd out of the dish (sauces and dressings go in a separate pot), avoids dishes known for a strong smell at the desk, takes at most 40 minutes or says to cook it the night before, and ends with a packing step. The app has no tiffin label yet.

### `parsi-sindhi-and-coastal-karnataka.toml`: Parsi, Sindhi and coastal Karnataka

### `salads-soups-bowls-and-drinks.toml`: Salads, soups, bowls and drinks

### `south-asian-neighbours.toml`: South Asian neighbours

### `south-indian-breakfast-and-tiffin.toml`: South Indian: breakfast and tiffin

### `south-indian-curries-dals-and-rasams.toml`: South Indian: curries, dals and rasams

### `south-indian-more-home-cooking.toml`: South Indian: more home cooking

### `south-indian-rice-sides-and-sweets.toml`: South Indian: rice, sides and sweets

### `southeast-asian.toml`: Southeast Asian

### `street-food-and-chaat.toml`: Street food and chaat

### `sweets-and-festive.toml`: Sweets and festive

### `thai.toml`: Thai

### `west-indian-gujarat-and-rajasthan.toml`: West Indian: Gujarat and Rajasthan

### `west-indian-maharashtra-and-goa.toml`: West Indian: Maharashtra and Goa
