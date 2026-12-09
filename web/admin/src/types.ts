// The admin API's responses (src/recipe_app/admin/app.py). Read only in phase 2.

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
