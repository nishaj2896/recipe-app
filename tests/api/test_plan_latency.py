"""ADR-0023 rule 12: a week plan within 300 ms at the 95th percentile.

Timed in process through the API over Postgres holding the real book, so the
numbers are server time: validation, the candidate query, the planner and
the JSON body. The planner works on the book's mains and their pairings, so
the real book, not the synthetic search gate, is what it scales with.
"""

import time

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine

from recipe_app.api.app import create_app
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.infra.postgres import PostgresRecipeRepository
from recipe_app.services.search import RecipeService
from tests.apps import KEYS, NOW
from tests.gate.benchmark import TOLERANCE, percentile

pytestmark = pytest.mark.anyio

BUDGET_P95_MS = 300
ROUNDS = 20
DAYS = [f"2026-12-{day:02d}" for day in range(7, 14)]
# The heaviest bodies the screens send: every cuisine, a full pantry, a
# target, and the busiest food rules.
BODIES: dict[str, dict[str, object]] = {
    "surprise me": {"days": DAYS},
    "high protein 30 g+": {
        "days": DAYS,
        "goal": "high_protein",
        "min_plate_protein_g": 30,
    },
    "vegetarian, pantry, use-up": {
        "days": DAYS,
        "diet": "vegetarian",
        "ingredient_ids": ["paneer", "spinach", "potato", "okra", "toor-dal"],
        "use_up_ingredient_ids": ["spinach"],
        "goal": "lighter_meals",
    },
}


async def test_a_week_plan_is_within_budget(
    seeded_database_url: str, real_catalog: IngredientCatalog
) -> None:
    # Pooled, as in production: a new connection per request is not server time.
    engine = create_async_engine(seeded_database_url)
    try:
        service = RecipeService(
            catalog=real_catalog,
            repository=await PostgresRecipeRepository.open(engine, real_catalog),
            keys=KEYS,
            clock=lambda: NOW,
        )
        app = create_app(catalog=real_catalog, service=service)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            slow = {}
            for name, body in BODIES.items():
                samples = []
                for seed in range(ROUNDS + 2):
                    started = time.perf_counter()
                    response = await client.post(
                        "/api/v1/plans/week", json={**body, "seed": seed}
                    )
                    elapsed = (time.perf_counter() - started) * 1000
                    response.raise_for_status()
                    if seed >= 2:  # The first two warm the caches.
                        samples.append(elapsed)
                p95 = percentile(samples, 95)
                p50 = percentile(samples, 50)
                print(f"{name}: p50 {p50:.0f} ms, p95 {p95:.0f} ms")
                # Shared runners are noisy, as in the search gate.
                if p95 > BUDGET_P95_MS * TOLERANCE:
                    slow[name] = round(p95)
            assert not slow, f"over {BUDGET_P95_MS} ms x {TOLERANCE} at p95: {slow}"
    finally:
        await engine.dispose()
