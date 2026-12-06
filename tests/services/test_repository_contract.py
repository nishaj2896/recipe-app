"""The RecipeRepository contract. Every adapter runs these.

The seed loads at import, not in a fixture, because the Hypothesis strategies
below need its ingredient ids when the module is collected.
"""

import asyncio
from collections.abc import Iterator
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from recipe_app.domain.catalog import Diet, IngredientClass
from recipe_app.domain.content import RecipeWithContent
from recipe_app.domain.cursor import Position
from recipe_app.domain.deck import Deck, position_after
from recipe_app.domain.matching import AllStaplesMatch, ScoredMatch, resolve_pantry
from recipe_app.domain.planner import PLAN_COURSES
from recipe_app.domain.ranking import SearchFilters, passes_filters, rank
from recipe_app.domain.recipe_search import QueryResolver, find
from recipe_app.domain.tags import Allergen, Course, Mood, Weather
from recipe_app.infra.data import load_catalog, load_recipe_book
from recipe_app.infra.memory import InMemoryRecipeRepository
from recipe_app.infra.postgres import PostgresRecipeRepository
from recipe_app.services.ports import RecipeRepository
from tests.domain.factories import DATA_DIR

CATALOG = load_catalog(DATA_DIR)
BOOK = load_recipe_book(CATALOG, DATA_DIR)
SEED = BOOK.recipes
STAPLE = IngredientClass.STAPLE
USED = sorted({item.id for recipe in SEED for item in recipe.ingredients})
CORE_IDS = [i for i in USED if CATALOG.by_id[i].ingredient_class is not STAPLE]
STAPLE_IDS = [i for i in USED if CATALOG.by_id[i].ingredient_class is STAPLE]


@pytest.fixture(scope="module", params=["memory", "postgres"])
def repository(request: pytest.FixtureRequest) -> Iterator[RecipeRepository]:
    """Each adapter over the seed. Module scope, so Hypothesis can use it."""
    if request.param == "memory":
        yield InMemoryRecipeRepository(SEED, BOOK.content)
        return
    url: str = request.getfixturevalue("seeded_database_url")
    # No pool: every test step runs in its own event loop via asyncio.run, and
    # a pooled asyncpg connection can't move between loops.
    engine = create_async_engine(url, poolclass=NullPool)
    yield asyncio.run(PostgresRecipeRepository.open(engine, CATALOG))
    asyncio.run(engine.dispose())


def test_detail_round_trips_for_every_recipe(repository: RecipeRepository) -> None:
    """Same recipe; amounts survive numeric(9, 3), and steps, amounts and
    pairings keep their order.
    """
    by_id = {recipe.id: recipe for recipe in SEED}
    for recipe in SEED:
        assert asyncio.run(repository.detail(recipe.id)) == RecipeWithContent(
            recipe=recipe,
            content=BOOK.content[recipe.id],
            pairs=tuple(by_id[pair] for pair in recipe.tags.pairs_with),
        )


def test_detail_of_unknown_id_is_none(repository: RecipeRepository) -> None:
    assert asyncio.run(repository.detail(UUID(int=0))) is None


def test_summaries_keep_the_order_asked_and_skip_unknown_and_repeats(
    repository: RecipeRepository,
) -> None:
    first, second, third = SEED[5], SEED[0], SEED[42]
    asked = [first.id, UUID(int=0), second.id, first.id, third.id]
    assert asyncio.run(repository.summaries(asked)) == (first, second, third)


def test_summaries_of_nothing_is_empty(repository: RecipeRepository) -> None:
    assert asyncio.run(repository.summaries([])) == ()


@settings(max_examples=200, deadline=None)
@given(
    # Staple ids too: a request of only staples leaves pantry.have empty, and
    # then only the all-staples recipes can show.
    have=st.lists(
        st.sampled_from(CORE_IDS + STAPLE_IDS), min_size=1, max_size=8, unique=True
    ),
    out_of=st.lists(st.sampled_from(STAPLE_IDS), max_size=4, unique=True),
    diet=st.none() | st.sampled_from(Diet),
    max_total_minutes=st.none() | st.integers(1, 600),
    hidden=st.sets(st.sampled_from([recipe.id for recipe in SEED]), max_size=5),
    limit=st.integers(1, 8),
    min_total_minutes=st.none() | st.integers(1, 90),
    jain=st.booleans(),
    avoid_allergens=st.frozensets(st.sampled_from(Allergen), max_size=3),
    avoid_ingredient_ids=st.frozensets(st.sampled_from(USED), max_size=3),
    courses=st.frozensets(st.sampled_from(Course), max_size=3),
    moods=st.frozensets(st.sampled_from(Mood), max_size=3),
    weather=st.frozensets(st.sampled_from(Weather), max_size=3),
    high_protein=st.booleans(),
    high_fibre=st.booleans(),
    no_onion_garlic=st.booleans(),
    lighter_carbs=st.booleans(),
    iron_rich=st.booleans(),
)
def test_ranked_pages_through_exactly_the_domain_ranking(
    repository: RecipeRepository,
    have: list[str],
    out_of: list[str],
    diet: Diet | None,
    max_total_minutes: int | None,
    hidden: set[UUID],
    limit: int,
    min_total_minutes: int | None,
    jain: bool,
    avoid_allergens: frozenset[Allergen],
    avoid_ingredient_ids: frozenset[str],
    courses: frozenset[Course],
    moods: frozenset[Mood],
    weather: frozenset[Weather],
    high_protein: bool,
    high_fibre: bool,
    no_onion_garlic: bool,
    lighter_carbs: bool,
    iron_rich: bool,
) -> None:
    """Walking every page gives the domain's ranking of every recipe, in order
    (ADR-0007 rule 6), with every filter and mood pick (ADR-0012 rules 4 to
    6). Small pages, so the keyset resume runs many times.
    """
    pantry = resolve_pantry(
        ingredient_ids=have, excluded_staples=out_of, catalog=CATALOG
    )
    filters = SearchFilters(
        diet=diet,
        max_total_minutes=max_total_minutes,
        hidden_recipe_ids=frozenset(hidden),
        min_total_minutes=min_total_minutes,
        jain=jain,
        avoid_allergens=avoid_allergens,
        avoid_ingredient_ids=avoid_ingredient_ids,
        courses=courses,
        moods=moods,
        weather=weather,
        high_protein=high_protein,
        high_fibre=high_fibre,
        no_onion_garlic=no_onion_garlic,
        lighter_carbs=lighter_carbs,
        iron_rich=iron_rich,
    )
    expected = rank(SEED, pantry, filters)

    scored: list[ScoredMatch] = []
    all_staples: list[AllStaplesMatch] = []
    after = Position()
    for _ in range(len(SEED) + 1):
        page = asyncio.run(repository.ranked(pantry, filters, after, limit))
        assert len(page.scored) <= limit
        assert len(page.all_staples) <= limit
        if not (page.scored or page.all_staples):
            break
        scored += page.scored
        all_staples += page.all_staples
        after = position_after(Deck(page.scored, page.all_staples), after)

    assert scored == list(expected.scored)
    assert all_staples == list(expected.all_staples)


def test_ranked_applies_the_filters(repository: RecipeRepository) -> None:
    pantry = resolve_pantry(
        ingredient_ids=CORE_IDS, excluded_staples=[], catalog=CATALOG
    )
    filters = SearchFilters(diet=Diet.VEGAN, max_total_minutes=20)

    page = asyncio.run(repository.ranked(pantry, filters, Position(), 20))
    shown = [m.recipe for m in page.scored] + [m.recipe for m in page.all_staples]

    assert shown
    assert all(recipe.diet is Diet.VEGAN for recipe in shown)
    assert all(recipe.total_minutes <= 20 for recipe in shown)


def test_ranked_applies_the_food_rules(repository: RecipeRepository) -> None:
    pantry = resolve_pantry(
        ingredient_ids=CORE_IDS, excluded_staples=[], catalog=CATALOG
    )
    filters = SearchFilters(
        diet=Diet.VEGETARIAN,
        jain=True,
        avoid_allergens=frozenset({Allergen.PEANUTS}),
        avoid_ingredient_ids=frozenset({"coconut-milk"}),
        min_total_minutes=20,
    )

    page = asyncio.run(repository.ranked(pantry, filters, Position(), 20))
    shown = [m.recipe for m in page.scored] + [m.recipe for m in page.all_staples]

    assert shown
    for recipe in shown:
        assert recipe.jain
        assert Allergen.PEANUTS not in recipe.allergens
        assert "coconut-milk" not in {item.id for item in recipe.ingredients}
        assert recipe.total_minutes >= 20


def test_gluten_free_keeps_recipes_whose_only_gluten_is_oats(
    repository: RecipeRepository,
) -> None:
    oat_only = {r.id for r in BOOK.recipes if r.gluten_only_from_oats}
    assert oat_only, "the book has oat recipes whose only gluten is oats"
    pantry = resolve_pantry(
        ingredient_ids=["gluten-free-oats"], excluded_staples=[], catalog=CATALOG
    )
    filters = SearchFilters(avoid_allergens=frozenset({Allergen.GLUTEN}))

    page = asyncio.run(repository.ranked(pantry, filters, Position(), 200))
    shown = [m.recipe for m in page.scored] + [m.recipe for m in page.all_staples]

    assert oat_only & {recipe.id for recipe in shown}
    for recipe in shown:
        assert Allergen.GLUTEN not in recipe.allergens or recipe.gluten_only_from_oats


def test_ranked_puts_the_best_fit_first(repository: RecipeRepository) -> None:
    pantry = resolve_pantry(
        ingredient_ids=CORE_IDS, excluded_staples=[], catalog=CATALOG
    )
    filters = SearchFilters(
        courses=frozenset({Course.MAINS}),
        moods=frozenset({Mood.SPICY, Mood.TANGY}),
        weather=frozenset({Weather.RAINY_DAY_COSY}),
    )

    page = asyncio.run(repository.ranked(pantry, filters, Position(), 20))

    assert page.scored
    for match in page.scored:
        assert Course.MAINS in match.recipe.tags.courses
    fits = [m.fit for m in page.scored]
    assert fits == sorted(fits, reverse=True)
    # Spicy, tangy and rainy-day cosy all at once leads the seed's mains.
    assert fits[0] == 5
    assert fits[-1] < 5
    # Moods only lead (ADR-0012 rule 19): every match in a picked mood comes
    # before every match outside them.
    in_mood = [m.in_mood for m in page.scored]
    assert in_mood == sorted(in_mood, reverse=True)
    for match in page.scored:
        assert match.in_mood == bool(
            {Mood.SPICY, Mood.TANGY} & set(match.recipe.tags.moods)
        )


def _typed_texts() -> list[str]:
    """What people type: name and word starts, misspellings, ingredients
    and cuisines, drawn from the seed so every criterion is exercised.
    """
    texts: set[str] = {"thai", "south asian", "middle", "aloo", "xq"}
    for recipe in SEED[::7]:
        name = recipe.name.lower()
        texts.update({name[:2], name[:5], name})
        words = name.split()
        if len(words) > 1:
            texts.add(words[-1][:4])
        if len(name) > 4:
            texts.add(name[:2] + name[3:])  # one letter dropped
            texts.add(name[:3] + name[2:])  # one letter doubled
    for item in list(CATALOG.by_id.values())[::25]:
        texts.add(item.name.lower()[:6])
    return sorted(t for t in texts if len(t) >= 2)


TYPED = _typed_texts()
RESOLVER = QueryResolver(CATALOG)


@settings(max_examples=150, deadline=None)
@given(
    text=st.sampled_from(TYPED),
    limit=st.integers(1, 20),
    offset=st.integers(0, 40),
)
def test_find_is_exactly_the_domain_search(
    repository: RecipeRepository, text: str, limit: int, offset: int
) -> None:
    """Postgres's trigram, LIKE and ingredient matches rank exactly as
    recipe_search.find does (ADR-0012 rule 10).
    """
    query = RESOLVER.resolve(text)

    assert asyncio.run(repository.find(query, limit, offset)) == find(
        SEED, query, limit, offset
    )


RULES = st.sampled_from(
    [
        SearchFilters(diet=Diet.VEGAN),
        SearchFilters(diet=Diet.VEGETARIAN, jain=True),
        SearchFilters(avoid_allergens=frozenset({Allergen.PEANUTS, Allergen.GLUTEN})),
        SearchFilters(avoid_ingredient_ids=frozenset({"paneer", "chicken"})),
        SearchFilters(no_onion_garlic=True, halal=True),
    ]
)


@settings(max_examples=100, deadline=None)
@given(
    text=st.sampled_from(TYPED),
    limit=st.integers(1, 20),
    offset=st.integers(0, 40),
    rules=RULES,
)
def test_find_with_food_rules_is_exactly_the_domain_search(
    repository: RecipeRepository,
    text: str,
    limit: int,
    offset: int,
    rules: SearchFilters,
) -> None:
    """With food rules, the recipes that keep them come first, in the same
    order and with the same counts as recipe_search.find (ADR-0012 rule 17).
    """
    query = RESOLVER.resolve(text)

    assert asyncio.run(repository.find(query, limit, offset, rules)) == find(
        SEED, query, limit, offset, rules
    )


def test_find_past_the_last_match_still_counts_the_fits(
    repository: RecipeRepository,
) -> None:
    query = RESOLVER.resolve("paneer")
    rules = SearchFilters(diet=Diet.VEGAN)
    total = find(SEED, query, 1, 0).total

    found = asyncio.run(repository.find(query, 20, total, rules))

    assert found.recipes == ()
    assert found.total == total > 0
    assert found.fit_total == find(SEED, query, 1, 0, rules).fit_total


def test_find_past_the_last_match_still_counts_them(
    repository: RecipeRepository,
) -> None:
    query = RESOLVER.resolve("paneer")
    total = find(SEED, query, 1, 0).total

    found = asyncio.run(repository.find(query, 20, total))

    assert found.recipes == ()
    assert found.total == total > 0


@pytest.mark.parametrize(
    "filters",
    [
        SearchFilters(),
        SearchFilters(
            diet=Diet.VEGETARIAN, avoid_allergens=frozenset({Allergen.DAIRY})
        ),
        SearchFilters(
            diet=Diet.VEGAN,
            jain=True,
            no_onion_garlic=True,
            hidden_recipe_ids=frozenset({SEED[0].id, SEED[1].id}),
            avoid_ingredient_ids=frozenset({"potato"}),
        ),
    ],
)
def test_plan_candidates_are_the_planner_courses_that_pass_the_filters(
    repository: RecipeRepository, filters: SearchFilters
) -> None:
    """ADR-0023 rule 5: the same recipes as the domain, in id order."""
    expected = tuple(
        sorted(
            (
                r
                for r in SEED
                if PLAN_COURSES & set(r.tags.courses) and passes_filters(r, filters)
            ),
            key=lambda r: str(r.id),
        )
    )
    assert expected
    assert asyncio.run(repository.plan_candidates(filters)) == expected
