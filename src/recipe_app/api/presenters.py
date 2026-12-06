"""Domain objects to wire schemas, in one place."""

from collections.abc import Sequence

from recipe_app.api.app_config import AppConfigFile
from recipe_app.api.labels import LabelsFile
from recipe_app.api.photos import PhotoLinks
from recipe_app.api.schemas import (
    AllergenSource,
    AppConfig,
    CardNutrition,
    CatalogIngredient,
    CategoryRef,
    FoundRecipe,
    FoundRecipes,
    IgnoredIngredient,
    IngredientRef,
    IngredientsResponse,
    Labels,
    Nutrition,
    PairCard,
    PlanAhead,
    PlanAheadStart,
    PlanAlternative,
    PlanAlternatives,
    PlannedPlate,
    PlateNutrition,
    PlatformAppConfig,
    RecipeCard,
    RecipeDetail,
    RecipeIngredient,
    RecipeSummaries,
    SearchResponse,
    StapleCategory,
    StapleKindGroup,
    StaplesResponse,
    SwapReason,
    Tier,
    WeekPlan,
)
from recipe_app.domain.catalog import Ingredient, IngredientCatalog
from recipe_app.domain.content import RecipeWithContent
from recipe_app.domain.matching import AllStaplesMatch, ScoredMatch
from recipe_app.domain.planner import Alternative, PlannedDay, Week, main_protein
from recipe_app.domain.recipe import Recipe
from recipe_app.domain.recipe_search import Found
from recipe_app.services.catalog import listed_ingredients, staple_groups
from recipe_app.services.search import SearchResult


def search_response(result: SearchResult, photos: PhotoLinks) -> SearchResponse:
    return SearchResponse(
        results=[
            _scored_card(m, photos)
            if isinstance(m, ScoredMatch)
            else _all_staples_card(m, photos)
            for m in result.deck.cards
        ],
        next_cursor=result.next_cursor,
        ignored_ingredients=[
            IgnoredIngredient(
                id=item.ingredient.id, name=item.ingredient.name, reason=item.reason
            )
            for item in result.ignored
        ],
    )


def recipe_detail(detail: RecipeWithContent, photos: PhotoLinks) -> RecipeDetail:
    recipe, content = detail.recipe, detail.content
    amounts = content.amounts if content else (None,) * len(recipe.ingredients)
    return RecipeDetail(
        id=recipe.id,
        name=recipe.name,
        prep_minutes=recipe.prep_minutes,
        cook_minutes=recipe.cook_minutes,
        total_minutes=recipe.total_minutes,
        diet=recipe.diet,
        plan_ahead=_plan_ahead(recipe),
        serves=content.serves if content else None,
        ingredients=[
            RecipeIngredient(
                id=item.id,
                name=item.name,
                amount=amount.value if amount else None,
                unit=amount.unit if amount else None,
            )
            for item, amount in zip(recipe.ingredients, amounts, strict=True)
        ],
        steps=list(content.steps) if content else [],
        image=photos.image(recipe.id, content.image if content else None),
        cuisine=recipe.tags.cuisine,
        courses=list(recipe.tags.courses),
        moods=list(recipe.tags.moods),
        jain=recipe.jain,
        allergens=[
            AllergenSource(
                allergen=allergen,
                ingredients=_refs(
                    tuple(i for i in recipe.ingredients if allergen in i.allergens)
                ),
            )
            for allergen in recipe.allergens
        ],
        gluten_free_oats=recipe.gluten_only_from_oats,
        pairs_with=[_pair(pair, photos) for pair in detail.pairs],
        nutrition=_nutrition(recipe),
    )


def found_recipes(found: Found, photos: PhotoLinks) -> FoundRecipes:
    return FoundRecipes(
        results=[
            FoundRecipe(
                id=recipe.id,
                name=recipe.name,
                cuisine=recipe.tags.cuisine,
                total_minutes=recipe.total_minutes,
                diet=recipe.diet,
                jain=recipe.jain,
                image=photos.image(recipe.id, recipe.image),
                allergens=list(recipe.allergens),
                gluten_free_oats=recipe.gluten_only_from_oats,
                ingredient_ids=[item.id for item in recipe.ingredients],
                nutrition=_card_nutrition(recipe),
                fits=recipe.id not in found.unfit,
            )
            for recipe in found.recipes
        ],
        total=found.total,
        fit_total=found.total if found.fit_total is None else found.fit_total,
    )


def recipe_summaries(recipes: Sequence[Recipe], photos: PhotoLinks) -> RecipeSummaries:
    return RecipeSummaries(results=[_pair(recipe, photos) for recipe in recipes])


def week_plan(week: Week, photos: PhotoLinks) -> WeekPlan:
    return WeekPlan(
        days=[_planned_plate(day, photos) for day in week.days],
        average=PlateNutrition(
            kcal=round(week.average("kcal")),
            protein_g=week.average("protein_g"),
            carbs_g=week.average("carbs_g"),
            fat_g=week.average("fat_g"),
            fibre_g=week.average("fibre_g"),
        ),
    )


def plan_alternatives(
    found: Sequence[Alternative], photos: PhotoLinks
) -> PlanAlternatives:
    return PlanAlternatives(
        results=[
            PlanAlternative(
                plate=_planned_plate(alternative.day, photos),
                reason=SwapReason(
                    kind=alternative.reason.kind,
                    ingredients=_named(
                        alternative.day, alternative.reason.ingredient_ids
                    ),
                ),
            )
            for alternative in found
        ]
    )


def _planned_plate(day: PlannedDay, photos: PhotoLinks) -> PlannedPlate:
    plate = day.plate
    wait = day.plan_ahead
    return PlannedPlate(
        date=day.date,
        kind=plate.kind,
        main=_pair(plate.main, photos),
        main_protein=main_protein(plate.main),
        sides=[_pair(side, photos) for side in plate.sides],
        nutrition=PlateNutrition(
            kcal=plate.kcal,
            protein_g=plate.protein_g,
            carbs_g=plate.carbs_g,
            fat_g=plate.fat_g,
            fibre_g=plate.fibre_g,
        ),
        total_minutes=plate.total_minutes,
        short_of_target=day.short_of_target,
        plan_ahead=None
        if wait is None
        else PlanAheadStart(
            starts_at=wait.starts_at.strftime("%Y-%m-%dT%H:%M"),
            wait_minutes=wait.wait_minutes,
            note=wait.note,
        ),
        reuses=_named(day, day.reuses),
    )


def _named(day: PlannedDay, ids: Sequence[str]) -> list[IngredientRef]:
    """Ids the plate's own parts use, with their names, in the order given."""
    names = {i.id: i.name for part in day.plate.parts for i in part.ingredients}
    return [IngredientRef(id=i, name=names.get(i, i)) for i in ids]


def _pair(recipe: Recipe, photos: PhotoLinks) -> PairCard:
    return PairCard(
        id=recipe.id,
        name=recipe.name,
        total_minutes=recipe.total_minutes,
        courses=list(recipe.tags.courses),
        diet=recipe.diet,
        jain=recipe.jain,
        allergens=list(recipe.allergens),
        gluten_free_oats=recipe.gluten_only_from_oats,
        ingredient_ids=[item.id for item in recipe.ingredients],
        image=photos.image(recipe.id, recipe.image),
        plan_ahead=_plan_ahead(recipe),
    )


def ingredients_response(
    catalog: IngredientCatalog, photos: PhotoLinks
) -> IngredientsResponse:
    return IngredientsResponse(
        ingredients=[
            CatalogIngredient(
                id=item.id,
                name=item.name,
                ingredient_class=item.ingredient_class.value,
                kind=None if item.kind is None else item.kind.value,
                category=CategoryRef(
                    id=item.category, name=catalog.categories[item.category].name
                ),
                diet=item.diet,
                search_terms=list(item.search_terms),
                image=photos.ingredient_image(item.id, item.image),
            )
            for item in listed_ingredients(catalog)
        ]
    )


def app_config_response(config: AppConfigFile) -> AppConfig:
    """The launch config without the release history the app never needs."""
    return AppConfig(
        ios=PlatformAppConfig(
            min_build=config.ios.min_build,
            recommended_build=config.ios.recommended_build,
        ),
        android=PlatformAppConfig(
            min_build=config.android.min_build,
            recommended_build=config.android.recommended_build,
        ),
        flags=dict(sorted(config.flags.items())),
    )


def staples_response(catalog: IngredientCatalog) -> StaplesResponse:
    return StaplesResponse(
        groups=[
            StapleKindGroup(
                kind=group.kind.value,
                categories=[
                    StapleCategory(
                        id=cat.category.id,
                        name=cat.category.name,
                        staples=_refs(cat.ingredients),
                    )
                    for cat in group.categories
                ],
            )
            for group in staple_groups(catalog)
        ]
    )


def _scored_card(match: ScoredMatch, photos: PhotoLinks) -> RecipeCard:
    return _card(
        match.recipe,
        Tier.SCORED,
        photos,
        # The only division by 10 for the percentage (ADR-0003 rule 8).
        match_percentage=match.match_tenths / 10,
        matched=match.matched,
        missing=match.missing,
        assumed=match.assumed,
        weather_fit=match.weather_fit,
        in_mood=match.in_mood,
    )


def _all_staples_card(match: AllStaplesMatch, photos: PhotoLinks) -> RecipeCard:
    return _card(
        match.recipe,
        Tier.ALL_STAPLES,
        photos,
        match_percentage=None,
        matched=(),
        missing=(),
        assumed=match.assumed,
        weather_fit=match.weather_fit,
        in_mood=match.in_mood,
    )


def _card(
    recipe: Recipe,
    tier: Tier,
    photos: PhotoLinks,
    *,
    match_percentage: float | None,
    matched: tuple[Ingredient, ...],
    missing: tuple[Ingredient, ...],
    assumed: tuple[Ingredient, ...],
    weather_fit: bool,
    in_mood: bool,
) -> RecipeCard:
    return RecipeCard(
        id=recipe.id,
        name=recipe.name,
        tier=tier,
        match_percentage=match_percentage,
        matched_ingredients=_refs(matched),
        missing_ingredients=_refs(missing),
        assumed_staples=_refs(assumed),
        prep_minutes=recipe.prep_minutes,
        cook_minutes=recipe.cook_minutes,
        total_minutes=recipe.total_minutes,
        diet=recipe.diet,
        plan_ahead=_plan_ahead(recipe),
        image=photos.image(recipe.id, recipe.image),
        cuisine=recipe.tags.cuisine,
        courses=list(recipe.tags.courses),
        moods=list(recipe.tags.moods),
        weather_fit=weather_fit,
        in_mood=in_mood,
        jain=recipe.jain,
        allergens=list(recipe.allergens),
        gluten_free_oats=recipe.gluten_only_from_oats,
        nutrition=_card_nutrition(recipe),
    )


def _nutrition(recipe: Recipe) -> Nutrition | None:
    facts = recipe.nutrition
    if facts is None:
        return None
    return Nutrition(
        kcal=facts.kcal,
        protein_g=facts.protein_g,
        carbs_g=facts.carbs_g,
        fat_g=facts.fat_g,
        fibre_g=facts.fibre_g,
        sugar_g=facts.sugar_g,
        badges=list(facts.badges),
    )


def _card_nutrition(recipe: Recipe) -> CardNutrition | None:
    facts = recipe.nutrition
    if facts is None:
        return None
    return CardNutrition(
        kcal=facts.kcal,
        protein_g=facts.protein_g,
        fibre_g=facts.fibre_g,
        badges=list(facts.badges),
    )


def _plan_ahead(recipe: Recipe) -> PlanAhead | None:
    wait = recipe.plan_ahead
    if wait is None:
        return None
    return PlanAhead(wait_minutes=wait.wait_minutes, note=wait.note)


def _refs(items: tuple[Ingredient, ...]) -> list[IngredientRef]:
    return [IngredientRef(id=item.id, name=item.name) for item in items]


def labels_response(labels: LabelsFile) -> Labels:
    """The labels file as sent, in the file's order (ADR-0025)."""
    return Labels.model_validate(labels.model_dump())
