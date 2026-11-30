"""The HTTP server span (ADR-0014 rules 5 and 6), against the in-memory app.

The gate itself (a trace from the request down to its SQL statements) runs
against Postgres in tests/chaos/test_trace_gate.py.
"""

import json
import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import SpanKind, StatusCode

from recipe_app.api.app import Tracing, create_app
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.infra.logs import JsonFormatter
from recipe_app.infra.tracing import TracingSettings, tracer_provider
from recipe_app.services.search import RecipeService
from tests.api.test_unavailable import DownRepository
from tests.apps import KEYS, NOW, AppFactory, client_for

pytestmark = pytest.mark.anyio

DETAIL = "/api/v1/recipes/01938e5c-0000-7000-8000-000000000000"
INCOMING = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


def provider_for(exporter: InMemorySpanExporter, ratio: float = 1.0) -> TracerProvider:
    provider = tracer_provider(
        TracingSettings(sample_ratio=ratio), SimpleSpanProcessor(exporter)
    )
    assert provider is not None
    return provider


@pytest.fixture
def traced(make_app: AppFactory, exporter: InMemorySpanExporter) -> FastAPI:
    app: FastAPI = make_app()
    return _with_tracing(app, Tracing(provider_for(exporter)))


def _with_tracing(app: FastAPI, tracing: Tracing) -> FastAPI:
    """make_app has no tracing parameter; rebuild with the same parts."""
    return create_app(
        catalog=_catalog(app),
        service=app.state.service,
        tracing=tracing,
    )


def _catalog(app: FastAPI) -> IngredientCatalog:
    catalog: IngredientCatalog = app.state.service._catalog
    return catalog


@pytest.fixture
def json_lines() -> Iterator[list[dict[str, object]]]:
    """Access lines as the JSON formatter writes them, at logging time, while
    the request's span is current."""
    lines: list[dict[str, object]] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(json.loads(JsonFormatter().format(record)))

    handler = Collect()
    access = logging.getLogger("recipe_app.access")
    access.addHandler(handler)
    level = access.level
    access.setLevel(logging.INFO)
    yield lines
    access.removeHandler(handler)
    access.setLevel(level)


def server_spans(exporter: InMemorySpanExporter) -> list[ReadableSpan]:
    return [s for s in exporter.get_finished_spans() if s.kind is SpanKind.SERVER]


async def test_one_server_span_per_request_named_by_its_route(
    traced: FastAPI, exporter: InMemorySpanExporter
) -> None:
    async with client_for(traced) as client:
        response = await client.get(DETAIL)

    [span] = server_spans(exporter)
    assert span.name == "GET /api/v1/recipes/{recipe_id}"
    assert span.attributes is not None
    assert dict(span.attributes) == {
        "http.request.method": "GET",
        "http.route": "/api/v1/recipes/{recipe_id}",
        "http.response.status_code": 404,
        "request_id": response.headers["x-request-id"],
    }
    # A 4xx is the client's problem, not the server's.
    assert span.status.status_code is StatusCode.UNSET


async def test_no_path_query_or_search_term_reaches_a_span(
    traced: FastAPI, exporter: InMemorySpanExporter
) -> None:
    async with client_for(traced) as client:
        await client.get("/api/v1/recipes?q=grandmas-secret-dal")
        await client.post(
            "/api/v1/recipes/search", json={"ingredient_ids": ["potato", "paneer"]}
        )

    spans = exporter.get_finished_spans()
    assert len(spans) == 2
    text = json.dumps([dict(s.attributes or {}) for s in spans])
    for secret in ("grandmas-secret-dal", "potato", "paneer", "?q="):
        assert secret not in text
    assert all("url.path" not in (s.attributes or {}) for s in spans)


async def test_the_probes_are_not_traced(
    traced: FastAPI, exporter: InMemorySpanExporter
) -> None:
    async with client_for(traced) as client:
        await client.get("/healthz")
        await client.get("/readyz")

    assert exporter.get_finished_spans() == ()


async def test_incoming_trace_context_is_ignored_by_default(
    traced: FastAPI, exporter: InMemorySpanExporter
) -> None:
    async with client_for(traced) as client:
        await client.get(DETAIL, headers={"traceparent": INCOMING})

    [span] = server_spans(exporter)
    assert span.parent is None
    assert trace.format_trace_id(span.context.trace_id) != INCOMING.split("-")[1]


async def test_incoming_trace_context_is_kept_when_trusted(
    make_app: AppFactory, exporter: InMemorySpanExporter
) -> None:
    app = _with_tracing(
        make_app(), Tracing(provider_for(exporter), trust_incoming=True)
    )
    async with client_for(app) as client:
        await client.get(DETAIL, headers={"traceparent": INCOMING})

    [span] = server_spans(exporter)
    assert span.parent is not None
    assert trace.format_trace_id(span.context.trace_id) == INCOMING.split("-")[1]


async def test_a_503_is_an_error_span_with_its_cause(
    real_catalog: IngredientCatalog, exporter: InMemorySpanExporter
) -> None:
    service = RecipeService(
        catalog=real_catalog, repository=DownRepository(), keys=KEYS, clock=lambda: NOW
    )
    app = create_app(
        catalog=real_catalog, service=service, tracing=Tracing(provider_for(exporter))
    )
    async with client_for(app) as client:
        await client.get(DETAIL)

    [span] = server_spans(exporter)
    assert span.status.status_code is StatusCode.ERROR
    assert span.attributes is not None
    assert span.attributes["recipe_app.unavailable_cause"] == "statement_timeout"
    assert span.attributes["http.response.status_code"] == 503


async def test_the_access_line_carries_the_trace_id(
    traced: FastAPI,
    exporter: InMemorySpanExporter,
    json_lines: list[dict[str, object]],
) -> None:
    async with client_for(traced) as client:
        await client.get(DETAIL)

    [span] = server_spans(exporter)
    [line] = json_lines
    assert line["trace_id"] == trace.format_trace_id(span.context.trace_id)
    assert line["span_id"] == trace.format_span_id(span.context.span_id)


async def test_an_unsampled_request_logs_no_trace_id(
    make_app: AppFactory,
    exporter: InMemorySpanExporter,
    json_lines: list[dict[str, object]],
) -> None:
    """A trace_id for a trace the sampler dropped would lead nowhere."""
    app = _with_tracing(make_app(), Tracing(provider_for(exporter, ratio=0)))
    async with client_for(app) as client:
        await client.get(DETAIL)

    assert exporter.get_finished_spans() == ()
    [line] = json_lines
    assert "trace_id" not in line


async def test_without_tracing_no_line_has_a_trace_id(
    make_app: AppFactory, json_lines: list[dict[str, object]]
) -> None:
    async with client_for(make_app()) as client:
        await client.get(DETAIL)

    [line] = json_lines
    assert "trace_id" not in line


async def test_fastapis_own_telemetry_stays_off(
    traced: FastAPI,
    exporter: InMemorySpanExporter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FastAPI 0.143 turns its own spans on when a global provider exists,
    with raw paths and query strings (ADR-0014 rule 5). Even with one, the
    only spans are ours."""
    provider = provider_for(exporter)
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    async with client_for(traced) as client:
        await client.get("/api/v1/recipes?q=grandmas-secret-dal")

    scopes = {
        s.instrumentation_scope.name
        for s in exporter.get_finished_spans()
        if s.instrumentation_scope is not None
    }
    assert scopes == {"recipe_app.api"}
