"""Prometheus metrics (ADR-0014 rules 3 and 4).

Each app gets its own registry, so tests that build many apps never see each
other's counts; production builds one app per process. Every label value
comes from a closed set: a route template or "unmatched", a method from a
fixed list, a status, a cause from `CAUSES`. Nothing a client sends can
create a new time series.
"""

import importlib.metadata
import os
import re
import threading
from collections.abc import Callable, Iterable
from wsgiref.simple_server import WSGIServer

from prometheus_client import (
    GC_COLLECTOR,
    PLATFORM_COLLECTOR,
    PROCESS_COLLECTOR,
    CollectorRegistry,
    Gauge,
    Histogram,
    start_http_server,
)
from prometheus_client import Counter as PromCounter
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

# Edges at the search's 200 ms p95 budget (Task 3) and the 8 s request
# deadline (ADR-0013 rule 7), so a dashboard counts exactly who met them.
DURATION_BUCKETS = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.2,
    0.3,
    0.5,
    1.0,
    2.0,
    4.0,
    8.0,
)

# The `cause` label of recipe_app_unavailable_total (ADR-0014 rule 4).
CAUSES = (
    "connect",
    "connection_lost",
    "statement_timeout",
    "statement_timeout_client",
    "cancelled",
    "refused",
    "pool_timeout",
    "deadline",
    "shed",
    "unknown",
)

# From the cause the 503 logs (recipe_app.infra.database.unavailable_cause)
# to its label. Matched in order, exact names before prefixes: "statement
# timeout (client)" must not fall into "statement timeout".
_LOGGED_CAUSES: tuple[tuple[str, str], ...] = (
    ("statement timeout (client)", "statement_timeout_client"),
    ("statement timeout", "statement_timeout"),
    ("query cancelled (", "cancelled"),
    ("connection lost (", "connection_lost"),
    ("database refused (", "refused"),
    ("connect timeout", "connect"),
    ("connection failed (", "connect"),
    ("pool timeout", "pool_timeout"),
)


def cause_label(logged: str) -> str:
    """The label for a logged database cause; "unknown" is a mapping bug."""
    for start, label in _LOGGED_CAUSES:
        if logged == start or (start.endswith("(") and logged.startswith(start)):
            return label
    return "unknown"


class Metrics:
    """One app's metrics, recorded by RequestContext and the 503 paths."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry(auto_describe=True)
        for standard in (PROCESS_COLLECTOR, PLATFORM_COLLECTOR, GC_COLLECTOR):
            self.registry.register(standard)
        self.request_duration = Histogram(
            "http_server_request_duration_seconds",
            "HTTP requests by route template, method and status; its _count "
            "gives rate and errors.",
            ("method", "route", "status"),
            buckets=DURATION_BUCKETS,
            registry=self.registry,
        )
        self.active_requests = Gauge(
            "http_server_active_requests",
            "Requests in flight in this process.",
            registry=self.registry,
        )
        self.unavailable = PromCounter(
            "recipe_app_unavailable",
            "503 answers by cause (ADR-0013 rule 1).",
            ("cause",),
            registry=self.registry,
        )
        # Every cause shows from the start, at 0, so a rate() over it works
        # before the first failure.
        for cause in CAUSES:
            self.unavailable.labels(cause=cause)
        self.unknown_ingredient = PromCounter(
            "recipe_app_unknown_ingredient",
            "Searches answered 422 /problems/unknown-ingredient: every problem "
            "in the request is an ingredient id this pod's catalog lacks. Junk "
            "ids count too, so alert only when it rises while pods report more "
            "than one catalog hash (ADR-0014 rule 9).",
            registry=self.registry,
        )
        self.catalog = Gauge(
            "recipe_app_catalog_info",
            "The catalog this process serves; always 1.",
            ("content_hash",),
            registry=self.registry,
        )
        build = Gauge(
            "recipe_app_build_info",
            "The release this process runs; always 1.",
            ("version", "revision"),
            registry=self.registry,
        )
        build.labels(version=_version(), revision=_revision()).set(1)

    def serve_catalog(self, content_hash: str) -> None:
        self.catalog.clear()
        self.catalog.labels(content_hash=content_hash).set(1)

    def watch_pool(self, status: Callable[[], "PoolStatus"]) -> None:
        self.registry.register(_PoolCollector(status))

    def count_unavailable(self, cause: str) -> None:
        """`cause` is a label from CAUSES; anything else counts as unknown."""
        self.unavailable.labels(cause=cause if cause in CAUSES else "unknown").inc()


type PoolStatus = tuple[int, int, int]
"""(in use, idle, overflow) connections, read when Prometheus scrapes."""


class _PoolCollector(Collector):
    def __init__(self, status: Callable[[], PoolStatus]) -> None:
        self.status = status

    def collect(self) -> Iterable[GaugeMetricFamily]:
        in_use, idle, overflow = self.status()
        family = GaugeMetricFamily(
            "recipe_app_db_pool_connections",
            "Pooled database connections. in_use plus idle is every open "
            "connection, against the limit of pool size plus max overflow; "
            "overflow is how many of those are past the pool size, already "
            "counted in in_use or idle, so never sum all three.",
            labels=("state",),
        )
        family.add_metric(("in_use",), in_use)
        family.add_metric(("idle",), idle)
        family.add_metric(("overflow",), overflow)
        yield family


class MetricsServer:
    """/metrics on its own port, never the API's (ADR-0014 rule 3).

    prometheus-client serves it from a thread, so a scrape never waits on the
    event loop, and a busy API never makes a scrape time out.
    """

    def __init__(self, server: WSGIServer, thread: threading.Thread) -> None:
        self._server = server
        self._thread = thread

    @classmethod
    def start(cls, metrics: Metrics, host: str, port: int) -> "MetricsServer":
        server, thread = start_http_server(port, addr=host, registry=metrics.registry)
        return cls(server, thread)

    @property
    def port(self) -> int:
        return int(self._server.server_port)

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


# Set by the image from its GIT_SHA build argument (ADR-0015 rule 5), and by
# scripts/dev.sh from the checkout.
REVISION_VARIABLE = "RECIPE_APP_REVISION"
# Up to 64: a SHA-256 git repository's commit ids are 64 characters.
_COMMIT = re.compile(r"[0-9a-f]{7,64}")


def _revision() -> str:
    """The git commit this process was built from, or "unknown". Anything but
    a commit sha is "unknown", so a stray value can't become a label."""
    value = os.environ.get(REVISION_VARIABLE, "")
    return value if _COMMIT.fullmatch(value) else "unknown"


def _version() -> str:
    try:
        return importlib.metadata.version("recipe-app")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"
