"""An in-memory RecipeRepository over the seed recipes (Task 1).

It ranks with the domain itself, so it is the reference the Postgres
adapter is tested against (ADR-0007 rule 6).
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from types import MappingProxyType
from uuid import UUID

from recipe_app.domain.content import RecipeContent, RecipeWithContent
from recipe_app.domain.cursor import Position
from recipe_app.domain.deck import resume
from recipe_app.domain.matching import Pantry
from recipe_app.domain.planner import PLAN_COURSES
from recipe_app.domain.ranking import Ranking, SearchFilters, passes_filters, rank
from recipe_app.domain.recipe import Recipe
from recipe_app.domain.recipe_search import Found, RecipeQuery, find


class InMemoryRecipeRepository:
    """Indexes recipes by id and by ingredient, the way Task 2's tables will."""

    def __init__(
        self,
        recipes: Iterable[Recipe],
        content: Mapping[UUID, RecipeContent] = MappingProxyType({}),
    ) -> None:
        by_id: dict[UUID, Recipe] = {}
        by_ingredient: defaultdict[str, list[Recipe]] = defaultdict(list)
        all_staples: list[Recipe] = []
        for recipe in recipes:
            if recipe.id in by_id:
                raise ValueError(f"duplicate recipe id {recipe.id}")
            by_id[recipe.id] = recipe
            for ingredient in recipe.ingredients:
                by_ingredient[ingredient.id].append(recipe)
            if recipe.all_staples:
                all_staples.append(recipe)
        self._by_id = MappingProxyType(by_id)
        self._by_ingredient = MappingProxyType(
            {key: tuple(value) for key, value in by_ingredient.items()}
        )
        self._all_staples = tuple(all_staples)
        self._content = MappingProxyType(
            {key: value for key, value in content.items() if key in by_id}
        )

    async def detail(self, recipe_id: UUID) -> RecipeWithContent | None:
        recipe = self._by_id.get(recipe_id)
        if recipe is None:
            return None
        return RecipeWithContent(
            recipe=recipe,
            content=self._content.get(recipe_id),
            pairs=tuple(
                self._by_id[pair]
                for pair in recipe.tags.pairs_with
                if pair in self._by_id
            ),
        )

    async def summaries(self, recipe_ids: Sequence[UUID]) -> tuple[Recipe, ...]:
        wanted = dict.fromkeys(recipe_ids)
        return tuple(self._by_id[i] for i in wanted if i in self._by_id)

    async def ranked(
        self, pantry: Pantry, filters: SearchFilters, after: Position, limit: int
    ) -> Ranking:
        remaining = resume(
            rank(self._candidates(pantry, filters), pantry, filters), after
        )
        return Ranking(
            scored=remaining.scored[:limit], all_staples=remaining.all_staples[:limit]
        )

    async def find(
        self,
        query: RecipeQuery,
        limit: int,
        offset: int,
        rules: SearchFilters | None = None,
    ) -> Found:
        return find(self._by_id.values(), query, limit, offset, rules)

    async def plan_candidates(self, filters: SearchFilters) -> tuple[Recipe, ...]:
        return tuple(
            sorted(
                (
                    recipe
                    for recipe in self._by_id.values()
                    if not PLAN_COURSES.isdisjoint(recipe.tags.courses)
                    and passes_filters(recipe, filters)
                ),
                key=lambda recipe: str(recipe.id),
            )
        )

    def _candidates(self, pantry: Pantry, filters: SearchFilters) -> Sequence[Recipe]:
        """Every recipe the ranking could show, without scanning them all."""
        found: dict[UUID, Recipe] = {}
        for ingredient_id in sorted(pantry.have):
            for recipe in self._by_ingredient.get(ingredient_id, ()):
                found.setdefault(recipe.id, recipe)
        for recipe in self._all_staples:
            # An unticked staple makes it core, and so no longer all staples.
            if not any(item.id in pantry.out_of for item in recipe.ingredients):
                found.setdefault(recipe.id, recipe)
        return [recipe for recipe in found.values() if passes_filters(recipe, filters)]
