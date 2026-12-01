"""Prometheus metrics (ADR-0014 rules 3 and 4).

Counts are read from the app's own registry, so each test sees only its own
requests. The separate port is tested against the real app in
tests/chaos/test_metrics_port.py.
"""

import asyncio

import pytest
from fastapi import FastAPI
from prometheus_client import generate_latest

from recipe_app.api.guards import Guards
from recipe_app.api.metrics import CAUSES, Metrics, cause_label
from recipe_app.domain.catalog import IngredientCatalog
from tests.api.test_unavailable import down_app
from tests.apps import AppFactory, client_for

pytestmark = pytest.mark.anyio

DURATION = "http_server_request_duration_seconds"
UNKNOWN_RECIPE = "/api/v1/recipes/01938e5c-0000-7000-8000-000000000000"


def metrics(app: FastAPI) -> Metrics:
    result: Metrics = app.state.metrics
    return result


def count(app: FastAPI, method: str, route: str, status: str) -> float:
    value = metrics(app).registry.get_sample_value(
        f"{DURATION}_count", {"method": method, "route": route, "status": status}
    )
    return value or 0


def unavailable(app: FastAPI, cause: str) -> float:
    value = metrics(app).registry.get_sample_value(
        "recipe_app_unavailable_total", {"cause": cause}
    )
    return value or 0


def series(app: FastAPI, name: str) -> list[dict[str, str]]:
    return [
        sample.labels
        for family in metrics(app).registry.collect()
        for sample in family.samples
        if sample.name == name
    ]


async def test_each_request_is_counted_once_by_route_and_status(
    make_app: AppFactory,
) -> None:
    app = make_app()
    async with client_for(app) as client:
        for _ in range(3):
            await client.get("/api/v1/ingredients")
        await client.get(UNKNOWN_RECIPE)
        await client.get("/api/v1/recipes/not-a-uuid")
        await client.get("/healthz")

    assert count(app, "GET", "/api/v1/ingredients", "200") == 3
    assert count(app, "GET", "/api/v1/recipes/{recipe_id}", "404") == 1
    assert count(app, "GET", "/api/v1/recipes/{recipe_id}", "422") == 1
    assert count(app, "GET", "/healthz", "200") == 1
    # The buckets have edges at the 200 ms budget and the 8 s deadline.
    buckets = {
        labels["le"]
        for labels in series(app, f"{DURATION}_bucket")
        if labels["route"] == "/healthz"
    }
    assert {"0.2", "8.0", "+Inf"} <= buckets


async def test_junk_urls_add_one_series_not_one_each(make_app: AppFactory) -> None:
    """Every label value is a series Prometheus keeps in memory; a scan of
    random paths must not grow them (ADR-0014 rule 4)."""
    app = make_app()
    async with client_for(app) as client:
        for n in range(1000):
            await client.get(f"/wp-admin/{n}.php?id={n}")

    assert count(app, "GET", "unmatched", "404") == 1000
    routes = {labels["route"] for labels in series(app, f"{DURATION}_count")}
    assert routes == {"unmatched"}


async def test_an_odd_method_is_other(make_app: AppFactory) -> None:
    app = make_app()
    async with client_for(app) as client:
        await client.request("PROPFIND", "/api/v1/ingredients")

    methods = {labels["method"] for labels in series(app, f"{DURATION}_count")}
    assert methods == {"OTHER"}


async def test_a_503_from_the_database_counts_its_cause(
    real_catalog: IngredientCatalog,
) -> None:
    app = down_app(real_catalog)
    async with client_for(app) as client:
        await client.get(UNKNOWN_RECIPE)  # statement timeout
        await client.post(
            "/api/v1/recipes/search", json={"ingredient_ids": ["potato"]}
        )  # connection lost

    assert unavailable(app, "statement_timeout") == 1
    assert unavailable(app, "connection_lost") == 1
    assert count(app, "GET", "/api/v1/recipes/{recipe_id}", "503") == 1


async def test_shed_and_deadline_503s_count_their_cause(make_app: AppFactory) -> None:
    app = make_app(guards=Guards(max_in_flight=1, request_timeout=0.2))
    release = asyncio.Event()

    @app.get("/wait")
    async def wait() -> dict[str, str]:
        await release.wait()
        return {}

    async with client_for(app) as client:
        held = asyncio.create_task(client.get("/wait"))
        await asyncio.sleep(0.05)
        shed = await client.get("/api/v1/ingredients")
        timed_out = await held

    assert (shed.status_code, timed_out.status_code) == (503, 503)
    assert unavailable(app, "shed") == 1
    assert unavailable(app, "deadline") == 1


async def test_other_503s_are_not_unavailability(make_app: AppFactory) -> None:
    """/readyz's 503 while draining is a pod leaving, not a failure."""
    from recipe_app.api.readiness import begin_draining, stop_draining

    app = make_app()
    begin_draining()
    try:
        async with client_for(app) as client:
            await client.get("/readyz")
    finally:
        stop_draining()

    assert count(app, "GET", "/readyz", "503") == 1
    assert sum(unavailable(app, cause) for cause in CAUSES) == 0


async def test_every_cause_starts_at_zero(make_app: AppFactory) -> None:
    """So rate() over a cause works before its first failure."""
    app = make_app()

    causes = {labels["cause"] for labels in series(app, "recipe_app_unavailable_total")}
    assert causes == set(CAUSES)


async def test_requests_in_flight_go_up_and_back_down(make_app: AppFactory) -> None:
    app = make_app()
    release = asyncio.Event()

    @app.get("/wait")
    async def wait() -> dict[str, str]:
        await release.wait()
        return {}

    registry = metrics(app).registry
    async with client_for(app) as client:
        held = asyncio.create_task(client.get("/wait"))
        await asyncio.sleep(0.05)
        during = registry.get_sample_value("http_server_active_requests")
        release.set()
        await held

    assert (during, registry.get_sample_value("http_server_active_requests")) == (1, 0)


async def test_the_catalog_and_the_build_are_labelled(
    make_app: AppFactory, real_catalog: IngredientCatalog
) -> None:
    app = make_app()
    registry = metrics(app).registry

    assert (
        registry.get_sample_value(
            "recipe_app_catalog_info", {"content_hash": real_catalog.content_hash}
        )
        == 1
    )
    assert series(app, "recipe_app_build_info")[0]["version"] != ""


@pytest.mark.parametrize(
    ("value", "revision"),
    [
        (
            "0123456789abcdef0123456789abcdef01234567",
            "0123456789abcdef0123456789abcdef01234567",
        ),
        ("abc1234", "abc1234"),
        ("", "unknown"),
        ("unknown", "unknown"),
        ("main; rm -rf /", "unknown"),
    ],
)
async def test_build_info_names_the_commit_from_the_image(
    make_app: AppFactory,
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    revision: str,
) -> None:
    """ADR-0015 rule 5: the image's GIT_SHA reaches the dashboard; anything
    but a commit sha is "unknown"."""
    monkeypatch.setenv("RECIPE_APP_REVISION", value)
    app = make_app()

    [build] = series(app, "recipe_app_build_info")
    assert build["revision"] == revision


async def test_nothing_a_client_sends_reaches_a_label(make_app: AppFactory) -> None:
    app = make_app()
    async with client_for(app) as client:
        await client.get("/api/v1/recipes?q=secret-search-term")
        await client.get("/api/v1/recipes/01938e5c-0000-7000-8000-00000000beef")
        await client.get("/nope", headers={"X-Request-ID": "trace-me-12345"})

    exposition = generate_latest(metrics(app).registry).decode()
    for sent in ("secret-search-term", "beef", "trace-me-12345", "/nope"):
        assert sent not in exposition


@pytest.mark.parametrize(
    ("logged", "label"),
    [
        ("connect timeout", "connect"),
        ("connection failed (ConnectionRefusedError)", "connect"),
        ("connection failed (OSError)", "connect"),
        ("connection lost (57P01)", "connection_lost"),
        ("connection lost (ConnectionDoesNotExistError)", "connection_lost"),
        ("statement timeout", "statement_timeout"),
        ("statement timeout (client)", "statement_timeout_client"),
        ("query cancelled (57014)", "cancelled"),
        ("database refused (53300)", "refused"),
        ("pool timeout", "pool_timeout"),
        ("something new", "unknown"),
        ("statement timeout (something)", "unknown"),
    ],
)
def test_logged_causes_map_to_the_adr_labels(logged: str, label: str) -> None:
    """ADR-0014 rule 4's table, row by row."""
    assert cause_label(logged) == label
    assert label in CAUSES
