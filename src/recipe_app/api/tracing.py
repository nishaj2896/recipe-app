"""The HTTP server span, made by RequestContext (ADR-0014 rules 5 and 6).

It carries the route template and never the path or query string, so the
search terms people type never reach the trace store. Incoming trace
context is ignored unless TRACE_TRUST_INCOMING is on: the API is public, and
a client must not pick trace IDs or force sampling.
"""

from contextvars import Token

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)
from starlette.types import Scope

# Probes are polled every few seconds; their spans would bury real ones.
UNTRACED_PATHS = frozenset({"/healthz", "/readyz"})
_PROPAGATOR = TraceContextTextMapPropagator()


class ServerSpans:
    def __init__(self, provider: TracerProvider, *, trust_incoming: bool) -> None:
        self.tracer = provider.get_tracer("recipe_app.api")
        self.trust_incoming = trust_incoming

    def start(self, scope: Scope, method: str, request_id: str) -> Span | None:
        if scope["path"] in UNTRACED_PATHS:
            return None
        # An empty context, not the current one: every request is a new
        # trace unless the edge is trusted to have started it.
        parent = (
            _PROPAGATOR.extract(_headers(scope))
            if self.trust_incoming
            else otel_context.Context()
        )
        return self.tracer.start_span(
            method,
            context=parent,
            kind=SpanKind.SERVER,
            attributes={"http.request.method": method, "request_id": request_id},
        )


def finish_span(
    span: Span,
    *,
    method: str,
    route: str,
    status: int | None,
    failed: str | None,
    unavailable: str | None,
) -> None:
    span.update_name(f"{method} {route}")
    span.set_attribute("http.route", route)
    if status is not None:
        span.set_attribute("http.response.status_code", status)
    if unavailable is not None and status == 503:
        span.set_attribute("recipe_app.unavailable_cause", unavailable)
    if failed is not None:
        span.set_attribute("error.type", failed)
        span.set_status(Status(StatusCode.ERROR, failed))
    elif status is not None and status >= 500:
        span.set_status(Status(StatusCode.ERROR))
    span.end()


def use_span(span: Span) -> Token[otel_context.Context]:
    """Make `span` current; returns the token detach_span needs."""
    return otel_context.attach(trace.set_span_in_context(span))


def detach_span(token: Token[otel_context.Context]) -> None:
    otel_context.detach(token)


def _headers(scope: Scope) -> dict[str, str]:
    return {
        name.decode("latin-1"): value.decode("latin-1")
        for name, value in scope["headers"]
        if name in (b"traceparent", b"tracestate")
    }
