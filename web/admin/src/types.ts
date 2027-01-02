// The admin API's responses (src/recipe_app/admin/app.py and edit_routes.py).

export interface Me {
  email: string;
  role: string;
  can_edit: boolean;
}

export interface Totals {
  recipes: number;
  drafts: number;
  ingredients: number;
  last_publish: string | null;
  last_actor: string | null;
  read_only: boolean;
}

export interface RecipeSummary {
  id: string;
  name: string;
  cuisine: string | null;
  courses: string[];
  pairs_with: string[];
  version: number;
  status: string;
  published_at: string | null;
  publisher: string | null;
  photo: string | null;
}

export interface RecipePage {
  total: number;
  recipes: RecipeSummary[];
}

export interface Version {
  version: number;
  status: string;
  sha256: string;
  based_on: number | null;
  author: string;
  created_at: string;
  publisher: string | null;
  published_at: string | null;
}

export interface Answers {
  diet: string;
  allergens: string[];
  gluten_free: boolean;
  jain: boolean;
  halal: boolean;
  onion_garlic: boolean;
  badges: string[];
  iron_rich: boolean;
  photo: string | null;
}

export interface Ingredient {
  id: string;
  amount?: number;
  unit?: string;
  to_taste?: boolean;
  optional?: boolean;
  note?: string;
}

export interface RecipeDocument {
  id: string;
  name: string;
  serves?: number;
  prep_minutes?: number;
  cook_minutes?: number;
  cuisine?: string;
  courses?: string[];
  moods?: string[];
  image?: { version: string; sizes: number[]; alt: string };
  ingredients?: Ingredient[];
  steps?: string[];
  [field: string]: unknown;
}

export interface Recipe {
  id: string;
  file: string;
  position: number;
  status: string;
  published_version: number;
  version: number;
  document: RecipeDocument;
  ingredient_names: Record<string, string>;
  pair_names: Record<string, string>;
  answers: Answers | null;
  answers_problem: string | null;
  versions: Version[];
}

export interface FieldChange {
  field: string;
  old: unknown;
  new: unknown;
}

export interface Comparison {
  id: string;
  old_version: number;
  new_version: number;
  changes: FieldChange[];
  old_answers: Answers | null;
  new_answers: Answers | null;
  safety: { looser: string[]; stricter: string[]; notes: string[] } | null;
}

export interface CatalogItem {
  id: string;
  name: string;
  diet: string;
  allergens: string[];
  jain: boolean;
  search_terms: string[];
  units: string[];
}

export interface Catalog {
  units: string[];
  ingredients: CatalogItem[];
}

export interface Draft {
  recipe_id: string;
  version: number;
  based_on: number;
  status: string;
  author: string;
  created_at: string;
  document: RecipeDocument;
  changeset_id: string | null;
  /** The version the app shows now; a draft based on an older one is out of date. */
  published_version: number;
  /** Set when this version came from carrying an older draft. */
  carried: Carried | null;
}

/** Where each side's edits land: field names, or "steps.5" (items count from 1). */
export interface CarryPlaces {
  mine: string[];
  theirs: string[];
  both: string[];
  /** Each place both changed, with what the published version has there. */
  conflicts: Conflict[];
}

/** Places (as above) where the draft's value was kept, and the published
 * value: a field's value, or the list items it has instead (null: none). */
export interface Conflict {
  places: string[];
  published: unknown;
}

export interface Carried extends CarryPlaces {
  from_version: number;
  onto: number;
  /** Someone looked at every conflict; the draft can be submitted. */
  checked: boolean;
}

export interface PublishLogEntry {
  counter: number;
  at: string;
  actor: string;
  recipe_count: number;
  ingredient_count: number;
  changeset_id: string | null;
  changeset_title: string | null;
  recipes: { id: string; name: string; version: number }[];
}

export interface AuditEntry {
  id: number;
  at: string;
  actor: string;
  action: string;
  entity: "recipe" | "ingredient" | "changeset";
  entity_id: string;
  name: string;
  version: number | null;
  before_sha256: string | null;
  after_sha256: string | null;
  changeset_id: string | null;
  changeset_title: string | null;
  detail: Record<string, unknown>;
}

export interface AuditFilters {
  person: string;
  action: string;
  days: string;
  q: string;
}

export interface Problem {
  rule: string;
  message: string;
}

// One recipe's part of a check (admin/checks.py check_draft).
export interface RecipeCheck {
  id: string;
  version: number;
  name: string;
  load_error: string | null;
  problems: Problem[];
  looser: string[];
  stricter: string[];
  notes: string[];
}

export interface Preview extends RecipeCheck {
  answers: Answers | null;
}

export interface Report {
  report_version: number;
  passed: boolean;
  book_problems: string[];
  recipes: RecipeCheck[];
  looser_lines: string[];
  // Only when the changeset holds ingredient drafts (ADR-0028 phase 3b).
  catalog_problems?: string[];
  ingredients?: IngredientCheck[];
  affected?: AffectedRecipe[];
}

// Per-serving numbers that move, as [before, after].
export type NutritionChange = Partial<
  Record<
    "kcal" | "protein_g" | "carbs_g" | "fat_g" | "fibre_g" | "sugar_g",
    [number | null, number | null]
  >
>;

// One ingredient draft's part of a changeset check.
export interface IngredientCheck {
  id: string;
  version: number;
  name: string;
  retired: boolean;
  problems: string[];
  clashes: string[];
  recipes: number;
}

// A recipe an ingredient change reaches, with what moves.
export interface AffectedRecipe {
  id: string;
  name: string;
  ingredients?: string[];
  looser: string[];
  stricter: string[];
  notes: string[];
  problems?: Problem[];
  nutrition: NutritionChange;
}

// The editor's live "What this changes" panel (checks.ingredient_impact).
export interface IngredientImpact extends IngredientCheck {
  catalog_problems: string[];
  affected: AffectedRecipe[];
  load_error?: string;
}

export interface NutrientEntry {
  id: string;
  fdc_id?: number;
  fdc_name?: string;
  state?: string;
  kcal?: number;
  protein_g?: number;
  carbs_g?: number;
  fat_g?: number;
  fibre_g?: number;
  sugar_g?: number;
  iron_mg?: number;
  proxy?: boolean;
  proxy_reason?: string;
  variant_of?: string;
  [extra: string]: unknown;
}

export interface WeightEntry {
  id: string;
  unit: string;
  grams: number;
}

export interface IngredientFields {
  id: string;
  name: string;
  class: "A" | "B" | "S";
  kind?: "fresh" | "pantry";
  diet: "vegan" | "vegetarian" | "egg" | "non_veg";
  category: string;
  search_terms?: string[];
  allergens?: string[];
  jain?: boolean;
  retired?: boolean;
  image?: { version: string; sizes: number[]; alt: string };
  [extra: string]: unknown;
}

export interface IngredientDocument {
  ingredient: IngredientFields;
  nutrients?: NutrientEntry[];
  weights?: WeightEntry[];
}

export interface CatalogCategory {
  id: string;
  name: string;
}

export interface CatalogRow {
  id: string;
  name: string;
  search_terms: string[];
  category: CatalogCategory;
  ingredient_class: "A" | "B" | "S";
  kind: string | null;
  diet: string;
  jain: boolean;
  allergens: string[];
  nutrition: "usda" | "closest" | "none";
  photo: string | null;
  used_in: number;
  retired: boolean;
  published_version: number;
  draft_version: number | null;
  draft_status: "draft" | "in_review" | null;
}

export interface CatalogList {
  categories: CatalogCategory[];
  ingredients: CatalogRow[];
}

export interface CatalogEntry {
  row: CatalogRow;
  document: IngredientDocument;
  categories: CatalogCategory[];
  recipe_names: string[];
}

export interface IngredientDraft {
  ingredient_id: string;
  version: number;
  based_on: number;
  status: "draft" | "in_review" | "published" | "superseded" | "rejected";
  author: string;
  created_at: string;
  document: IngredientDocument;
  changeset_id: string | null;
  published_version: number;
}

export interface ChangesetSummary {
  id: string;
  title: string;
  status: "open" | "submitted" | "withdrawn" | "published";
  author: string;
  created_at: string;
  updated_at: string;
  submitted_at: string | null;
  checked_at: string | null;
  recipe_count: number;
  ingredient_count: number;
  passed: boolean | null;
  looser: number;
  stricter: number;
}

export interface Tick {
  line: string;
  actor: string;
  at: string;
  reason: string;
}

// One ask to publish, and what the publisher did with it.
export interface PublishRequest {
  id: string;
  requested_by: string;
  requested_at: string;
  reason: string;
  status: "pending" | "running" | "published" | "refused";
  started_at: string | null;
  finished_at: string | null;
  outcome: string | null;
  publish_counter: number | null;
}

export interface ChangesetDetail extends ChangesetSummary {
  report: Report | null;
  report_current: boolean;
  drafts: Draft[];
  ticks: Tick[];
  requests: PublishRequest[];
  // False until recipes stop coming from Git (ADR-0028 phase 3a).
  publishing_on: boolean;
  ingredients: IngredientDraft[];
  // False until the catalog stops coming from Git (phase 3b).
  ingredient_publishing_on: boolean;
}
