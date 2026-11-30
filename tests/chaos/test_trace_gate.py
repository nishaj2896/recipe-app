"""The Task 5 gate, traces half: one trace runs from the HTTP request down to
the SQL statements it made (ADR-0014 rules 5, 7 and 11).

The app is the one build_app makes for production, over real Postgres, with
spans sent to memory instead of a collector.
"""

import json
import logging
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import SpanKind, StatusCode

from recipe_app.api import app as app_module
from recipe_app.domain.recipe import Recipe
from recipe_app.infra.logs import JsonFormatter
from recipe_app.infra.tracing import TracingSettings, tracer_provider
from tests.apps import client_for
from tests.chaos.proxy import ChaosProxy

pytestmark = pytest.mark.anyio

PANTRY = ["potato", "paneer", "spinach"]


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture
async def traced(
    api_env: pytest.MonkeyPatch,
    bare_app_logger: object,
    exporter: InMemorySpanExporter,
) -> AsyncIterator[AsyncClient]:
    # As if OTEL_EXPORTER_OTLP_ENDPOINT were set, with memory for the collector.
    def to_memory(settings: TracingSettings) -> object:
        return tracer_provider(settings, SimpleSpanProcessor(exporter))

    api_env.setattr(app_module, "tracer_provider", to_memory)
    app: FastAPI = app_module.build_app()
    async with app.router.lifespan_context(app), client_for(app) as client:
        yield client


@pytest.fixture
def access_lines() -> Iterator[list[dict[str, object]]]:
    lines: list[dict[str, object]] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(json.loads(JsonFormatter().format(record)))

    handler = Collect()
    logging.getLogger("recipe_app.access").addHandler(handler)
    yield lines
    logging.getLogger("recipe_app.access").removeHandler(handler)


async def test_a_trace_spans_the_request_and_its_sql(
    traced: AsyncClient,
    exporter: InMemorySpanExporter,
    access_lines: list[dict[str, object]],
) -> None:
    exporter.clear()  # the catalog read at startup ran outside any request
    response = await traced.post(
        "/api/v1/recipes/search", json={"ingredient_ids": PANTRY}
    )

    assert response.status_code == 200
    spans = exporter.get_finished_spans()
    [server] = [s for s in spans if s.kind is SpanKind.SERVER]
    queries = [s for s in spans if s.kind is SpanKind.CLIENT]
    assert server.name == "POST /api/v1/recipes/search"
    assert queries, "the search made no traced SQL statement"
    for query in queries:
        assert query.context.trace_id == server.context.trace_id
        assert query.parent is not None
        assert query.parent.span_id == server.context.span_id
        assert query.attributes is not None
        assert query.attributes["db.system.name"] == "postgresql"
    statements = [statement(q) for q in queries]
    assert any("SELECT" in text for text in statements)
    # The access line leads to this trace.
    [line] = [x for x in access_lines if x.get("route") == "/api/v1/recipes/search"]
    assert line["trace_id"] == trace.format_trace_id(server.context.trace_id)


async def test_spans_hold_the_sql_text_never_the_values(
    traced: AsyncClient, exporter: InMemorySpanExporter
) -> None:
    """Rule 7: the statement is our own code; the bound values are the pantry."""
    exporter.clear()
    await traced.post("/api/v1/recipes/search", json={"ingredient_ids": PANTRY})
    await traced.get("/api/v1/recipes?q=grandmas-secret-dal")

    everything = json.dumps(
        [
            {**dict(s.attributes or {}), "name": s.name}
            for s in exporter.get_finished_spans()
        ]
    )
    for value in (*PANTRY, "grandmas-secret-dal", "secret"):
        assert value not in everything


def statement(span: ReadableSpan) -> str:
    return str((span.attributes or {}).get("db.query.text", ""))


async def test_a_failed_statement_is_an_error_span_without_its_message(
    traced: AsyncClient,
    exporter: InMemorySpanExporter,
    proxy: ChaosProxy,
    seed: tuple[Recipe, ...],
) -> None:
    """A Postgres error message can quote a value, so only its class is kept."""
    exporter.clear()
    proxy.freeze_on(b"WHERE recipes.id =")  # times out at the client budget
    response = await traced.get(f"/api/v1/recipes/{seed[0].id}")
    proxy.restore()

    assert response.status_code == 503
    failed = [
        s
        for s in exporter.get_finished_spans()
        if s.kind is SpanKind.CLIENT and s.status.status_code is StatusCode.ERROR
    ]
    assert failed
    for span in failed:
        assert span.status.description == (span.attributes or {})["error.type"]
    [server] = [s for s in exporter.get_finished_spans() if s.kind is SpanKind.SERVER]
    assert server.status.status_code is StatusCode.ERROR
