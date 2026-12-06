"""The v1 wire format. Domain objects never leave the API layer as they are.

Requests reject unknown fields; responses may gain fields, so clients must
ignore fields they don't recognise.
"""

import datetime as dt
from collections.abc import Hashable, Iterable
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
from recipe_app.domain.planner import (
    MAX_DAYS,
    Goal,
    MainProtein,
    PlateKind,
    ReasonKind,
    SwapPart,
)
from recipe_app.domain.recipe_search import (
    DEFAULT_RESULTS,
    MAX_OFFSET,
    MAX_QUERY_LENGTH,
    MAX_RESULTS,
    MIN_QUERY_LENGTH,
)
from recipe_app.domain.tags import Allergen, Course, Cuisine, Mood, Weather
from recipe_app.domain.units import Unit

MAX_INGREDIENT_IDS = 50
MAX_EXCLUDED_STAPLES = 100
MAX_HIDDEN_RECIPE_IDS = 200
MAX_TIME_FILTER_MINUTES = 600
MAX_AVOID_INGREDIENT_IDS = 50
JAIN_DIETS = frozenset({Diet.VEGETARIAN, Diet.VEGAN})
MAX_PLAN_SAVED_IDS = 500
MAX_SEED = 2**31 - 1
# A local wall-clock time, 00:00 to 23:59 (ADR-0023 rule 11).
CLOCK = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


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
    halal: bool = Field(
        False,
        strict=True,
        description=(
            "Leaves out recipes with pork, lard, gelatin or alcohol"
            " (ADR-0012 rule 16). It can't vouch for how meat was slaughtered."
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


class KeepPlate(BaseModel):
    """A plate the person chose or swapped in."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    date: dt.date
    main_id: UUID
    side_ids: Annotated[
        list[UUID],
        Field(
            max_length=2,
            json_schema_extra=_UNIQUE,
            description="The carb and the fresh side, if any.",
        ),
        AfterValidator(_unique),
    ] = []


def _one_per_date(plates: list[KeepPlate]) -> list[KeepPlate]:
    _unique([plate.date for plate in plates])
    return plates


Plates = Annotated[
    list[KeepPlate], Field(max_length=MAX_DAYS), AfterValidator(_one_per_date)
]


class PlanWeekRequest(BaseModel):
    """A week of dinners (ADR-0023 rule 1). Nothing in it is stored."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    days: Annotated[
        list[dt.date],
        Field(
            min_length=1,
            max_length=MAX_DAYS,
            json_schema_extra=_UNIQUE,
            description="The days to plan, as dates in the person's own calendar.",
        ),
        AfterValidator(_unique),
    ]
    ingredient_ids: Annotated[
        list[IngredientId],
        Field(max_length=MAX_INGREDIENT_IDS, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    excluded_staples: Annotated[
        list[IngredientId],
        Field(max_length=MAX_EXCLUDED_STAPLES, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    diet: Diet | None = None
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
    no_onion_garlic: bool = Field(False, strict=True)
    halal: bool = Field(False, strict=True)
    hidden_recipe_ids: Annotated[
        list[UUID],
        Field(max_length=MAX_HIDDEN_RECIPE_IDS, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    goal: Goal = Goal.NONE
    # The same steps as PROTEIN_STEPS; a test keeps them in step.
    min_plate_protein_g: Literal[20, 25, 30, 35] | None = Field(
        None, description="Protein a plate should reach, in g; null for any."
    )
    cuisines: Annotated[
        list[Cuisine],
        Field(
            max_length=len(Cuisine),
            json_schema_extra=_UNIQUE,
            description='Mains only from these; empty for "Surprise me".',
        ),
        AfterValidator(_unique),
    ] = []
    dinner_time: Annotated[str, StringConstraints(pattern=CLOCK)] = Field(
        "19:00", description="Local wall-clock time, HH:MM."
    )
    saved_recipe_ids: Annotated[
        list[UUID],
        Field(max_length=MAX_PLAN_SAVED_IDS, json_schema_extra=_UNIQUE),
        AfterValidator(_unique),
    ] = []
    use_up_ingredient_ids: Annotated[
        list[IngredientId],
        Field(
            max_length=MAX_INGREDIENT_IDS,
            json_schema_extra=_UNIQUE,
            description="Starred pantry items; plates that use them rank higher.",
        ),
        AfterValidator(_unique),
    ] = []
    keep: Plates = Field(
        [], description="Plates to keep as they are and plan the rest around."
    )
    seed: int = Field(
        0,
        ge=0,
        le=MAX_SEED,
        strict=True,
        description='Same body and seed, same week. "Shuffle" sends another.',
    )

    @field_validator("jain")
    @classmethod
    def _needs_vegetarian(cls, value: bool, info: ValidationInfo) -> bool:
        if value and "diet" in info.data and info.data["diet"] not in JAIN_DIETS:
            raise PydanticCustomError("jain_diet", "needs diet vegetarian or vegan")
        return value

    @field_validator("keep")
    @classmethod
    def _keep_in_days(
        cls, value: list[KeepPlate], info: ValidationInfo
    ) -> list[KeepPlate]:
        _in_days((plate.date for plate in value), info)
        return value


def _in_days(dates: Iterable[dt.date], info: ValidationInfo) -> None:
    # Days that failed validation are missing here; that error is enough.
    days = info.data.get("days")
    if days is not None and any(d not in days for d in dates):
        raise PydanticCustomError("plan_day", "every date must be one of days")


class PlanAlternativesRequest(PlanWeekRequest):
    """Three swaps for one day (ADR-0023 rule 2)."""

    date: dt.date = Field(description="The day to swap; one of `days`.")
    part: SwapPart = Field(description="Swap the whole plate, the main or the side.")
    week: Plates = Field(
        [], description="The week as it stands; the day to swap may be left out."
    )

    @field_validator("date")
    @classmethod
    def _date_in_days(cls, value: dt.date, info: ValidationInfo) -> dt.date:
        _in_days((value,), info)
        return value

    @field_validator("week")
    @classmethod
    def _week_in_days(
        cls, value: list[KeepPlate], info: ValidationInfo
    ) -> list[KeepPlate]:
        _in_days((plate.date for plate in value), info)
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
    in_mood: bool = Field(
        description="Has a requested mood and is dealt with them, before every "
        "card that is not; always false when no mood is requested "
        "(ADR-0012 rule 19)."
    )
    jain: bool = Field(
        description="Vegan or vegetarian with no onion, garlic, roots, "
        "mushrooms or honey (ADR-0012 rule 2)."
    )
    allergens: list[Allergen] = Field(
        description="Best-effort: ready-made ingredients can hide allergens."
    )
    gluten_free_oats: bool = Field(
        description="Its only gluten is oats: made with oats labelled "
        "gluten-free, it is gluten-free (ADR-0012 rule 18)."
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
    gluten_free_oats: bool = Field(
        description="Its only gluten is oats: made with oats labelled "
        "gluten-free, it is gluten-free (ADR-0012 rule 18)."
    )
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
    gluten_free_oats: bool = Field(
        description="Its only gluten is oats: made with oats labelled "
        "gluten-free, it is gluten-free (ADR-0012 rule 18)."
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
    gluten_free_oats: bool = Field(
        description="Its only gluten is oats: made with oats labelled "
        "gluten-free, it is gluten-free (ADR-0012 rule 18)."
    )
    ingredient_ids: list[str] = Field(
        description="Every ingredient, so the app can count what the pantry "
        "has without sending it."
    )
    nutrition: CardNutrition | None = Field(
        description="Null until the recipe's nutrition is synced."
    )
    fits: bool = Field(
        description="Whether it keeps the food rules sent; true when none are."
    )


class RecipeSummaries(BaseModel):
    """Saved recipes for the cookbook (ADR-0019): the same fields as a
    pairing, enough to list each one and check it against food rules."""

    results: list[PairCard] = Field(
        description="In the order asked. An id with no recipe is left out: "
        "keep it saved, it may be back after the next sync."
    )


class PlateNutrition(BaseModel):
    """One serving of each part added up: an estimate (ADR-0023 rule 4)."""

    kcal: int
    protein_g: float
    carbs_g: float
    fat_g: float
    fibre_g: float


class PlanAheadStart(BaseModel):
    """When to start a wait, for a day-before reminder (ADR-0023 rule 11)."""

    starts_at: str = Field(
        description="Local date and time with no zone, YYYY-MM-DDTHH:MM; the "
        "device schedules it in its own time zone."
    )
    wait_minutes: int
    note: str = Field(description='Finishes "Plan ahead: ", as in ADR-0009.')


class PlannedPlate(BaseModel):
    date: dt.date
    kind: PlateKind = Field(
        description="`complete` when the main is a whole dinner with no carb."
    )
    main: PairCard
    main_protein: MainProtein
    sides: list[PairCard] = Field(description="The carb first, then a fresh side.")
    nutrition: PlateNutrition
    total_minutes: int = Field(description="The longest part's total time.")
    short_of_target: bool = Field(
        description="No plate that fits the food rules reached "
        "`min_plate_protein_g`; this is the closest."
    )
    plan_ahead: PlanAheadStart | None
    reuses: list[IngredientRef] = Field(
        description="Fresh ingredients an earlier day of the week also uses."
    )


class WeekPlan(BaseModel):
    days: list[PlannedPlate] = Field(
        description="In date order. A day no plate fits is left out."
    )
    average: PlateNutrition


class SwapReason(BaseModel):
    kind: ReasonKind = Field(
        description="`reuses` something already bought for the week, "
        "everything is `in_kitchen`, or `buy` these few things."
    )
    ingredients: list[IngredientRef]


class PlanAlternative(BaseModel):
    plate: PlannedPlate
    reason: SwapReason


class PlanAlternatives(BaseModel):
    results: list[PlanAlternative] = Field(description="Best first, at most 3.")


class FindQuery(BaseModel):
    """Recipe search's query parameters (ADR-0012 rule 10): the typed text,
    the page, and the food rules it sorts by (rule 17). The rules never hide
    a result: the recipes that keep them come first, and each result says
    whether it does.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    q: str = Field(min_length=MIN_QUERY_LENGTH, max_length=MAX_QUERY_LENGTH)
    limit: int = Field(DEFAULT_RESULTS, ge=1, le=MAX_RESULTS)
    offset: int = Field(0, ge=0, le=MAX_OFFSET)
    diet: Diet | None = None
    jain: bool = Field(False, description="Needs `diet` vegetarian or vegan.")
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
    no_onion_garlic: bool = False
    halal: bool = False

    @field_validator("jain")
    @classmethod
    def _needs_vegetarian(cls, value: bool, info: ValidationInfo) -> bool:
        # A diet that failed validation is missing here; that error is enough.
        if value and "diet" in info.data and info.data["diet"] not in JAIN_DIETS:
            raise PydanticCustomError("jain_diet", "needs diet vegetarian or vegan")
        return value

    def any(self) -> bool:
        """Whether any rule is set; with none, search sorts as it always has."""
        return (
            self.diet is not None
            or self.jain
            or bool(self.avoid_allergens)
            or bool(self.avoid_ingredient_ids)
            or self.no_onion_garlic
            or self.halal
        )


class FoundRecipes(BaseModel):
    results: list[FoundRecipe]
    total: int = Field(description='Every match, for "See all 41 recipes".')
    fit_total: int = Field(
        description="The matches that keep the food rules sent, which come "
        "first; every match when none are sent (ADR-0012 rule 17)."
    )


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


class PlatformAppConfig(BaseModel):
    """Build gates for one platform (stovekin-mobile ADR-0010 rule 10)."""

    min_build: int = Field(
        ge=0, description="Builds below this show a full-screen update page."
    )
    recommended_build: int = Field(
        ge=0, description="Builds below this show a dismissible update banner."
    )


class AppConfig(BaseModel):
    """What the mobile app reads at launch. Store links are never sent: the
    app holds them itself."""

    ios: PlatformAppConfig
    android: PlatformAppConfig
    flags: dict[str, bool] = Field(
        description="Feature switches; a flag the app does not see counts as on."
    )


class LabelChoice(BaseModel):
    """One entry of a fixed list, as both apps show it (ADR-0025)."""

    id: str
    label: str


class DietLabel(LabelChoice):
    short: str = Field(description="The chip's shorter form.")
    hint: str = Field(description="The second line on the food rules screen.")


class CourseLabel(LabelChoice):
    short: str = Field(description="The chip's shorter form.")


class WeatherLabel(LabelChoice):
    pick: str = Field(description="The badge on a card that suits this weather.")


class FreeFromLabel(LabelChoice):
    hint: str = Field(description="The second line on the food rules screen.")


class Labels(BaseModel):
    """The words for every fixed list, each in display order (ADR-0025).
    An app shows a value it does not know by its label here, and hides it
    only when no label is given."""

    diets: list[DietLabel]
    times: list[LabelChoice]
    courses: list[CourseLabel]
    moods: list[LabelChoice]
    weather: list[WeatherLabel]
    cuisines: list[LabelChoice]
    allergens: list[LabelChoice]
    free_from: list[FreeFromLabel]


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
