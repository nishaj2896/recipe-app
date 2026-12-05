"""The Plan my week use cases: a week of dinner plates, and swaps for one day
(ADR-0023)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, time
from uuid import UUID

from recipe_app.domain.catalog import Diet, IngredientCatalog
from recipe_app.domain.matching import PantryError, resolve_pantry
from recipe_app.domain.planner import (
    DEFAULT_DINNER_TIME,
    Alternative,
    Goal,
    KeptPlate,
    PlanRequest,
    SwapPart,
    Week,
    alternatives,
    kept_plate,
    plan_week,
)
from recipe_app.domain.ranking import SearchFilters
from recipe_app.domain.tags import Allergen, Cuisine
from recipe_app.services.ports import RecipeRepository


@dataclass(frozen=True, slots=True)
class PlanQuery:
    """A week request, already bounded and typed by the API layer."""

    days: Sequence[date]
    ingredient_ids: Sequence[str] = ()
    excluded_staples: Sequence[str] = ()
    diet: Diet | None = None
    jain: bool = False
    avoid_allergens: frozenset[Allergen] = field(default_factory=frozenset)
    avoid_ingredient_ids: frozenset[str] = field(default_factory=frozenset)
    no_onion_garlic: bool = False
    halal: bool = False
    hidden_recipe_ids: frozenset[UUID] = field(default_factory=frozenset)
    goal: Goal = Goal.NONE
    min_plate_protein_g: int | None = None
    cuisines: frozenset[Cuisine] = field(default_factory=frozenset)
    dinner_time: time = DEFAULT_DINNER_TIME
    saved_recipe_ids: frozenset[UUID] = field(default_factory=frozenset)
    use_up_ingredient_ids: frozenset[str] = field(default_factory=frozenset)
    keep: Mapping[date, KeptPlate] = field(default_factory=dict)
    seed: int = 0


class PlanService:
    """Builds the planner's inputs from a query and one repository call."""

    def __init__(
        self, *, catalog: IngredientCatalog, repository: RecipeRepository
    ) -> None:
        self._catalog = catalog
        self._repository = repository

    async def week(self, query: PlanQuery) -> Week:
        """Raises PantryError for ingredient ids the catalog doesn't know."""
        request = self._request(query)
        candidates = await self._repository.plan_candidates(self._filters(query))
        return plan_week(candidates, request)

    async def alternatives(
        self,
        query: PlanQuery,
        *,
        on: date,
        part: SwapPart,
        week: Mapping[date, KeptPlate],
    ) -> tuple[Alternative, ...]:
        """Three swaps for `on`, planned around the rest of `week` (rule 2).

        A plate in `week` whose recipe is gone or now breaks the food rules is
        left out, so the swaps are planned as if that day were empty.
        """
        request = self._request(query)
        candidates = await self._repository.plan_candidates(self._filters(query))
        by_id = {recipe.id: recipe for recipe in candidates}
        plates = {
            day: plate
            for day, kept in week.items()
            if (plate := kept_plate(kept, by_id)) is not None
        }
        return alternatives(candidates, request, plates, on, part)

    def _request(self, query: PlanQuery) -> PlanRequest:
        avoided = [
            f"avoid_ingredient_ids: unknown ingredient {i!r}"
            for i in sorted(query.avoid_ingredient_ids)
            if i not in self._catalog.by_id
        ]
        try:
            pantry = resolve_pantry(
                ingredient_ids=query.ingredient_ids,
                excluded_staples=query.excluded_staples,
                catalog=self._catalog,
            )
        except PantryError as error:
            raise PantryError(
                error.problems + avoided, unknown=error.unknown + len(avoided)
            ) from None
        if avoided:
            raise PantryError(avoided, unknown=len(avoided))
        return PlanRequest(
            dates=tuple(sorted(query.days)),
            pantry=pantry,
            goal=query.goal,
            min_plate_protein_g=query.min_plate_protein_g,
            cuisines=query.cuisines,
            dinner_time=query.dinner_time,
            saved_recipe_ids=query.saved_recipe_ids,
            # A starred item only boosts; one the pantry lacks has nothing to use up.
            use_up_ingredient_ids=query.use_up_ingredient_ids & pantry.have,
            keep=query.keep,
            seed=query.seed,
        )

    @staticmethod
    def _filters(query: PlanQuery) -> SearchFilters:
        return SearchFilters(
            diet=query.diet,
            hidden_recipe_ids=query.hidden_recipe_ids,
            jain=query.jain,
            avoid_allergens=query.avoid_allergens,
            avoid_ingredient_ids=query.avoid_ingredient_ids,
            no_onion_garlic=query.no_onion_garlic,
            halal=query.halal,
        )
