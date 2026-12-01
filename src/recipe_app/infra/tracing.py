"""OpenTelemetry traces (ADR-0014 rules 5 to 8).

Off unless an OTLP endpoint is set. When on, the provider is built here from
our own validated settings (endpoint, service name, sampler) rather than the
SDK reading those OTEL_* variables by itself. The exporter and the resource
still read the standard variables we don't set (OTEL_EXPORTER_OTLP_HEADERS,
_CERTIFICATE, _COMPRESSION, OTEL_RESOURCE_ATTRIBUTES), which pass through
unchecked. The provider is passed to whoever makes spans rather than
installed globally: a global provider would wake FastAPI's built-in
telemetry (rule 5).
"""

import asyncio
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import SpanKind, Status, StatusCode
from sqlalchemy import event
from sqlalchemy.engine import Connection, ExceptionContext, ExecutionContext
from sqlalchemy.ext.asyncio import AsyncEngine

# A dead collector must cost at most this, per export and at shutdown (rule 8).
EXPORT_TIMEOUT_SECONDS = 2
# Spans waiting for export; past this, new spans are dropped, never queued.
MAX_QUEUED_SPANS = 2048


@dataclass(frozen=True, slots=True)
class TracingSettings:
    endpoint: str | None = None
    service_name: str = "recipe-app-api"
    sample_ratio: float = 1.0
    trust_incoming: bool = False


def tracer_provider(
    settings: TracingSettings, processor: SpanProcessor | None = None
) -> TracerProvider | None:
    """The provider, or None when tracing is off. Tests pass a processor
    over an in-memory exporter instead of the OTLP one."""
    if processor is None:
        if settings.endpoint is None:
            return None
        processor = BatchSpanProcessor(
            OTLPSpanExporter(
                endpoint=traces_url(settings.endpoint),
                timeout=EXPORT_TIMEOUT_SECONDS,
            ),
            max_queue_size=MAX_QUEUED_SPANS,
            export_timeout_millis=EXPORT_TIMEOUT_SECONDS * 1000,
        )
    provider = TracerProvider(
        resource=Resource.create({SERVICE_NAME: settings.service_name}),
        sampler=ParentBased(TraceIdRatioBased(settings.sample_ratio)),
    )
    provider.add_span_processor(processor)
    return provider


def traces_url(endpoint: str) -> str:
    """OTEL_EXPORTER_OTLP_ENDPOINT is the collector's base URL; the traces
    path goes on the end, as the OpenTelemetry spec has it."""
    return endpoint.rstrip("/") + "/v1/traces"


def instrument_engine(engine: AsyncEngine, provider: TracerProvider) -> None:
    """One CLIENT span per statement, a child of the request's span, with the
    parameterised SQL text and never the bound values (rule 7).

    Our own listener on SQLAlchemy's cursor events, not the OpenTelemetry
    contrib package: that one (0.66b2) refuses SQLAlchemy 2.1. Recording only
    what is listed here keeps rule 7 a property of our code.
    """
    tracer = provider.get_tracer("recipe_app.db")
    url = engine.url
    base: dict[str, str | int] = {
        "db.system.name": "postgresql",
        "db.namespace": url.database or "",
        "server.address": url.host or "",
    }
    if url.port is not None:
        base["server.port"] = url.port
    sync = engine.sync_engine

    @event.listens_for(sync, "before_cursor_execute")
    def _start(
        conn: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: ExecutionContext | None,
        executemany: bool,
    ) -> None:
        if context is None:
            return
        operation = statement.lstrip().split(None, 1)[0].upper() if statement else ""
        span = tracer.start_span(
            f"{operation} {url.database or ''}".strip(),
            kind=SpanKind.CLIENT,
            attributes={
                **base,
                "db.operation.name": operation,
                "db.query.text": statement,
            },
        )
        context._recipe_app_span = span  # type: ignore[attr-defined]

    @event.listens_for(sync, "after_cursor_execute")
    def _end(
        conn: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: ExecutionContext | None,
        executemany: bool,
    ) -> None:
        span = getattr(context, "_recipe_app_span", None)
        if span is not None:
            span.end()

    @event.listens_for(sync, "handle_error")
    def _failed(error: ExceptionContext) -> None:
        span = getattr(error.execution_context, "_recipe_app_span", None)
        if span is None:
            return
        # The class name only: a Postgres error message can quote a value.
        name = type(error.original_exception).__name__
        span.set_attribute("error.type", name)
        span.set_status(Status(StatusCode.ERROR, name))
        span.end()


async def shut_down(provider: TracerProvider) -> None:
    """Send what is queued, for at most EXPORT_TIMEOUT_SECONDS, off the loop."""
    await asyncio.to_thread(provider.force_flush, EXPORT_TIMEOUT_SECONDS * 1000)
    await asyncio.to_thread(provider.shutdown)


def redacted_endpoint(endpoint: str) -> str:
    """For the startup line: no user, password, query or fragment."""
    parts = urlsplit(endpoint)
    host = parts.hostname or ""
    if parts.port is not None:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))
