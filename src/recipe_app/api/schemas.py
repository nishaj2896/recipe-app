"""The v1 wire format. Domain objects never leave the API layer as they are.

Requests reject unknown fields; responses may gain fields, so clients must
ignore fields they don't recognise.
"""

from collections.abc import Hashable
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
)
from pydantic_core import PydanticCustomError

from recipe_app.domain.catalog import MAX_ID_LENGTH, SLUG, Diet
from recipe_app.domain.cursor import MAX_CURSOR_LENGTH
from recipe_app.domain.deck import MAX_DECK_SIZE
from recipe_app.domain.food_rules import LIGHTER_CARBS_BELOW_G
from recipe_app.domain.matching import IgnoredReason
from recipe_app.domain.nutrition_facts import Badge
from recipe_app.domain.tags import Allergen, Course, Cuisine, Mood, Weather
from recipe_app.domain.units import Unit

MAX_INGREDIENT_IDS = 50
MAX_EXCLUDED_STAPLES = 100
MAX_HIDDEN_RECIPE_IDS = 200
MAX_TIME_FILTER_MINUTES = 600
MAX_AVOID_INGREDIENT_IDS = 50
JAIN_DIETS = frozenset({Diet.VEGETARIAN, Diet.VEGAN})


def _unique[T: Hashable](items: list[T]) -> list[T]:
    seen: set[T] = set()
    for item in items:
        if item in seen:
            raise PydanticCustomError(
                "unique_items", "duplicate item {item}", {"item": repr(str(item))}
            )
        seen.add(item)
    return items


IngredientId = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=MAX_ID_LENGTH, pattern=f"^{SLUG.pattern}$"
    ),
]
_UNIQUE = {"uniqueItems": True}


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ingredient_ids: Annotated[
        list[IngredientId],
        Field(min_length=1, max_length=MAX_INGREDIENT_IDS, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ]
    excluded_staples: Annotated[
        list[IngredientId],
        Field(max_length=MAX_EXCLUDED_STAPLES, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    diet: Diet | None = None
    max_total_minutes: (
        Annotated[int, Field(ge=1, le=MAX_TIME_FILTER_MINUTES, strict=True)] | None
    ) = None
    hidden_recipe_ids: Annotated[
        list[UUID],
        Field(max_length=MAX_HIDDEN_RECIPE_IDS, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    limit: Annotated[int, Field(ge=1, le=MAX_DECK_SIZE, strict=True)] = MAX_DECK_SIZE
    cursor: Annotated[str, Field(min_length=1, max_length=MAX_CURSOR_LENGTH)] | None = (
        None
    )
    min_total_minutes: (
        Annotated[int, Field(ge=1, le=MAX_TIME_FILTER_MINUTES, strict=True)] | None
    ) = Field(None, description='With `max_total_minutes`; "1 hr+" sends 61.')
    jain: bool = Field(
        False,
        strict=True,
        description="Only Jain recipes; needs `diet` vegetarian or vegan.",
    )
    avoid_allergens: Annotated[
        list[Allergen],
        Field(max_length=len(Allergen), json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    avoid_ingredient_ids: Annotated[
        list[IngredientId],
        Field(max_length=MAX_AVOID_INGREDIENT_IDS, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    courses: Annotated[
        list[Course],
        Field(
            max_length=len(Course),
            json_schema_extra=_UNIQUE,
            description="A recipe needs at least one of them.",
        ),
        AfterValidator(_unique),
    ] = []
    moods: Annotated[
        list[Mood],
        Field(
            max_length=len(Mood),
            json_schema_extra=_UNIQUE,
            description="A recipe needs at least one; more of them ranks it higher.",
        ),
        AfterValidator(_unique),
    ] = []
    weather: Annotated[
        list[Weather],
        Field(
            max_length=len(Weather),
            json_schema_extra=_UNIQUE,
            description="Never removes a recipe; ones that suit any come first.",
        ),
        AfterValidator(_unique),
    ] = []
    high_protein: bool = Field(
        False,
        strict=True,
        description='Only recipes with the "high-protein" badge (ADR-0020 rule 7).',
    )
    high_fibre: bool = Field(
        False,
        strict=True,
        description='Only recipes with the "high-fibre" badge (ADR-0020 rule 7).',
    )
    no_onion_garlic: bool = Field(
        False,
        strict=True,
        description=(
            "Leaves out recipes with onion, garlic or another allium"
            " (ADR-0012 rule 15). Best-effort: ready-made ingredients can hide them."
        ),
    )
    lighter_carbs: bool = Field(
        False,
        strict=True,
        description=(
            f"Only recipes under {LIGHTER_CARBS_BELOW_G} g of carbohydrate a serving"
            " (ADR-0012 rule 15)."
        ),
    )
    iron_rich: bool = Field(
        False,
        strict=True,
        description=(
            "Only recipes with at least 4.2 mg of iron a serving and 1 mg per"
            " 100 kcal (ADR-0020 rule 9)."
        ),
    )

    @field_validator("min_total_minutes")
    @classmethod
    def _within_max(cls, value: int | None, info: ValidationInfo) -> int | None:
        most = info.data.get("max_total_minutes")
        if value is not None and most is not None and value > most:
            raise PydanticCustomError(
                "time_range", "must not be above max_total_minutes"
            )
        return value

    @field_validator("jain")
    @classmethod
    def _needs_vegetarian(cls, value: bool, info: ValidationInfo) -> bool:
        # A diet that failed validation is missing here; that error is enough.
        if value and "diet" in info.data and info.data["diet"] not in JAIN_DIETS:
            raise PydanticCustomError("jain_diet", "needs diet vegetarian or vegan")
        return value


class IngredientRef(BaseModel):
    id: str
    name: str


class IgnoredIngredient(BaseModel):
    id: str
    name: str
    reason: IgnoredReason


class Tier(StrEnum):
    SCORED = "scored"
    ALL_STAPLES = "all_staples"


class PlanAhead(BaseModel):
    """A hands-off wait of an hour or more that the times leave out (ADR-0009)."""

    wait_minutes: int
    note: str = Field(
        description='Finishes "Plan ahead: ", so it starts in lower case, '
        'such as "soak overnight".'
    )


class RecipeImageSize(BaseModel):
    width: int = Field(description="Square, in px.")
    url: str


class RecipeImage(BaseModel):
    url: str = Field(
        description="The 800 px photo: a full URL, or before the photos moved to "
        "their own host, a path on the web origin. Never reused for another "
        "picture, so it can be cached for a year (ADR-0021)."
    )
    alt: str
    sizes: list[RecipeImageSize] = Field(
        description="Every width the photo exists in, smallest first, for "
        "srcset or for picking the smallest that fills the screen."
    )


class CardNutrition(BaseModel):
    """Per serving, for a card's summary line and badges (ADR-0020 rule 7)."""

    kcal: int = Field(description="The app hides it when calories are turned off.")
    protein_g: float
    fibre_g: float
    badges: list[Badge] = Field(
        description="A card shows only the high-protein and high-fibre badges."
    )


class Nutrition(BaseModel):
    """Estimated per serving at `serves` from the main ingredients (ADR-0020).

    Cooking oil is not included; ghee and butter are. The servings stepper
    doesn't change these numbers.
    """

    kcal: int
    protein_g: float
    carbs_g: float
    fat_g: float
    fibre_g: float
    sugar_g: float
    badges: list[Badge] = Field(
        description="Food-label thresholds (EU 1924/2006): at most one protein "
        "and one fibre badge."
    )


class RecipeCard(BaseModel):
    id: UUID
    name: str
    tier: Tier
    match_percentage: Annotated[float, Field(ge=0, le=100)] | None = Field(
        description="Share of core weight matched; null on all-staples cards."
    )
    matched_ingredients: list[IngredientRef]
    missing_ingredients: list[IngredientRef]
    assumed_staples: list[IngredientRef]
    prep_minutes: int
    cook_minutes: int
    total_minutes: int
    diet: Diet
    plan_ahead: PlanAhead | None
    image: RecipeImage | None
    cuisine: Cuisine | None = Field(description="Null until the recipe is tagged.")
    courses: list[Course]
    moods: list[Mood]
    weather_fit: bool = Field(
        description="Suits a requested `weather`, for the weather badge."
    )
    jain: bool = Field(
        description="Vegan or vegetarian with no onion, garlic, roots, "
        "mushrooms or honey (ADR-0012 rule 2)."
    )
    allergens: list[Allergen] = Field(
        description="Best-effort: ready-made ingredients can hide allergens."
    )
    nutrition: CardNutrition | None = Field(
        description="Null until the recipe's nutrition is synced."
    )


class SearchResponse(BaseModel):
    results: list[RecipeCard]
    next_cursor: str | None
    ignored_ingredients: list[IgnoredIngredient]


class RecipeIngredient(IngredientRef):
    amount: float | None = Field(
        description="For the recipe's `serves`; null with `unit` when to taste."
    )
    unit: Unit | None


class AllergenSource(BaseModel):
    allergen: Allergen
    ingredients: list[IngredientRef]


class PairCard(BaseModel):
    """Enough of a paired recipe to show it and check it against food rules."""

    id: UUID
    name: str
    total_minutes: int
    courses: list[Course]
    diet: Diet
    jain: bool
    allergens: list[Allergen]
    ingredient_ids: list[str] = Field(
        description="So the app can hide a pick that uses an ingredient the "
        "food rules avoid."
    )
    image: RecipeImage | None
    plan_ahead: PlanAhead | None = Field(
        description="A wait the total time leaves out, so a list can tell a "
        "quick dish from one that soaks or chills first."
    )


class RecipeDetail(BaseModel):
    id: UUID
    name: str
    prep_minutes: int
    cook_minutes: int
    total_minutes: int
    diet: Diet
    plan_ahead: PlanAhead | None
    serves: int | None = Field(
        description="Servings the amounts are written for; null before a sync."
    )
    ingredients: list[RecipeIngredient]
    steps: list[str]
    image: RecipeImage | None
    cuisine: Cuisine | None = Field(description="Null until the recipe is tagged.")
    courses: list[Course]
    moods: list[Mood]
    jain: bool
    allergens: list[AllergenSource] = Field(
        description="Each allergen with the ingredients that bring it, in "
        "ingredient order. Best-effort: ready-made ingredients can hide allergens."
    )
    pairs_with: list[PairCard] = Field(
        description="Hand-picked recipes to serve alongside, in order. The app "
        "hides any that break the user's food rules (ADR-0012 rule 8)."
    )
    nutrition: Nutrition | None = Field(
        description="Null until the recipe's nutrition is synced."
    )


class FoundRecipe(BaseModel):
    """A recipe search result: enough for the dropdown and "See all"."""

    id: UUID
    name: str
    cuisine: Cuisine | None
    total_minutes: int
    diet: Diet
    jain: bool
    image: RecipeImage | None
    allergens: list[Allergen] = Field(
        description="Best-effort: ready-made ingredients can hide allergens."
    )
    ingredient_ids: list[str] = Field(
        description="Every ingredient, so the app can count what the pantry "
        "has without sending it."
    )
    nutrition: CardNutrition | None = Field(
        description="Null until the recipe's nutrition is synced."
    )


class RecipeSummaries(BaseModel):
    """Saved recipes for the cookbook (ADR-0019): the same fields as a
    pairing, enough to list each one and check it against food rules."""

    results: list[PairCard] = Field(
        description="In the order asked. An id with no recipe is left out: "
        "keep it saved, it may be back after the next sync."
    )


class FoundRecipes(BaseModel):
    results: list[FoundRecipe]
    total: int = Field(description='Every match, for "See all 41 recipes".')


class CategoryRef(BaseModel):
    id: str
    name: str


class CatalogIngredient(BaseModel):
    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True)

    id: str
    name: str
    ingredient_class: Literal["A", "B", "S"] = Field(alias="class")
    kind: Literal["fresh", "pantry"] | None
    category: CategoryRef
    diet: Diet
    search_terms: list[str]
    image: RecipeImage | None = Field(
        default=None,
        description="Its photo, for the pantry's shelf tiles (ADR-0021 rule 13).",
    )


class IngredientsResponse(BaseModel):
    ingredients: list[CatalogIngredient]


class StapleCategory(BaseModel):
    id: str
    name: str
    staples: list[IngredientRef]


class StapleKindGroup(BaseModel):
    kind: Literal["fresh", "pantry"]
    categories: list[StapleCategory]


class StaplesResponse(BaseModel):
    groups: list[StapleKindGroup]


class Health(BaseModel):
    status: Literal["ok"]


class Ready(BaseModel):
    status: Literal["ready"]


class FieldError(BaseModel):
    field: str
    message: str


class Problem(BaseModel):
    """RFC 9457 problem details; every error response uses this body."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    errors: list[FieldError] | None = None
    request_id: str | None = Field(
        None,
        description=(
            "Server errors (5xx) only: the X-Request-ID of this request, so "
            "a report of the error can be matched to the server's logs."
        ),
    )
