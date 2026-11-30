"""/metrics on its own port, from the app build_app makes for production
(ADR-0014 rules 3 and 4), with the database link the chaos proxy controls."""

from collections.abc import AsyncIterator

import httpx
import pytest
from httpx import AsyncClient
from prometheus_client.parser import text_string_to_metric_families

from recipe_app.api.app import build_app
from recipe_app.domain.recipe import Recipe
from tests.apps import client_for
from tests.chaos.proxy import ChaosProxy

pytestmark = pytest.mark.anyio


@pytest.fixture
async def served(
    api_env: pytest.MonkeyPatch, bare_app_logger: object
) -> AsyncIterator[tuple[AsyncClient, str]]:
    """The API client and the metrics URL."""
    app = build_app()
    async with app.router.lifespan_context(app), client_for(app) as client:
        yield client, f"http://127.0.0.1:{app.state.metrics_server.port}/metrics"


async def scrape(url: str) -> dict[tuple[str, tuple[tuple[str, str], ...]], float]:
    async with httpx.AsyncClient() as client:
        response = await client.get(url)
    response.raise_for_status()
    return {
        (sample.name, tuple(sorted(sample.labels.items()))): sample.value
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    }


async def test_metrics_are_on_their_own_port_not_the_apis(
    served: tuple[AsyncClient, str], seed: tuple[Recipe, ...]
) -> None:
    api, url = served
    on_api = await api.get("/metrics")
    await api.get(f"/api/v1/recipes/{seed[0].id}")

    samples = await scrape(url)

    assert on_api.status_code == 404
    detail = (("method", "GET"), ("route", "/api/v1/recipes/{recipe_id}"))
    key = ("http_server_request_duration_seconds_count", (*detail, ("status", "200")))
    assert samples[key] == 1
    # The pool gauge reads the real engine: the request used and returned
    # its one connection (the chaos settings allow 1 + 0).
    assert samples[("recipe_app_db_pool_connections", (("state", "in_use"),))] == 0
    assert samples[("recipe_app_db_pool_connections", (("state", "idle"),))] == 1
    assert ("process_resident_memory_bytes", ()) in samples


async def test_the_database_down_shows_as_connect_503s(
    served: tuple[AsyncClient, str], proxy: ChaosProxy, seed: tuple[Recipe, ...]
) -> None:
    api, url = served
    await proxy.refuse()
    for _ in range(3):
        await api.get(f"/api/v1/recipes/{seed[0].id}")
    await proxy.listen_again()

    samples = await scrape(url)

    assert samples[("recipe_app_unavailable_total", (("cause", "connect"),))] == 3
    assert samples[("recipe_app_unavailable_total", (("cause", "unknown"),))] == 0
