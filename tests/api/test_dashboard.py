"""The dashboard reads only metrics the app exports (ADR-0014 rule 10).

Renaming a metric or a label must fail here, not leave a panel silently
empty in Grafana.
"""

import json
import re
from pathlib import Path

from fastapi import FastAPI

from recipe_app.api.metrics import CAUSES, Metrics
from tests.apps import AppFactory

DASHBOARD = (
    Path(__file__).parents[2] / "observability/grafana/dashboards/recipe-app.json"
)
# Every series on the dashboard carries a {job="recipe-app-api"} selector, so
# a name followed by { is a series the dashboard reads.
SERIES = re.compile(r"([a-zA-Z_:][a-zA-Z0-9_:]*)\{")
LABEL_MATCH = re.compile(r'(\w+)\s*(?:=~|!~|=|!=)\s*"([^"]*)"')
BY = re.compile(r"\bby \(([^)]*)\)")


def exprs() -> list[str]:
    dashboard = json.loads(DASHBOARD.read_text())
    return [
        target["expr"]
        for panel in dashboard["panels"]
        for target in panel.get("targets", [])
    ]


def exported(app: FastAPI) -> dict[str, set[str]]:
    """Every sample name the app exposes, with the labels it carries."""
    metrics: Metrics = app.state.metrics
    names: dict[str, set[str]] = {}
    for family in metrics.registry.collect():
        for sample in family.samples:
            names.setdefault(sample.name, set()).update(sample.labels)
    return names


def test_every_series_on_the_dashboard_is_exported(make_app: AppFactory) -> None:
    app = make_app()
    metrics: Metrics = app.state.metrics
    # Histogram and labelled series only appear once something is recorded.
    metrics.request_duration.labels(method="GET", route="/x", status="200").observe(0.1)
    metrics.watch_pool(lambda: (1, 2, 0))
    names = exported(app)
    labels = set().union(*names.values()) | {"job", "instance", "le"}

    used = {name for expr in exprs() for name in SERIES.findall(expr)}
    assert used, "the pattern found no series; it is out of date"
    assert used <= set(names), used - set(names)
    for expr in exprs():
        for label, _ in LABEL_MATCH.findall(expr):
            assert label in labels, (label, expr)
        for group in BY.findall(expr):
            for label in group.split(","):
                assert label.strip() in labels, (label, expr)


def test_the_dashboard_explains_every_cause() -> None:
    """The 503 panel's description names the causes an on-call reads most."""
    dashboard = json.loads(DASHBOARD.read_text())
    (panel,) = [p for p in dashboard["panels"] if p["title"] == "503s by cause"]
    for cause in ("connect", "shed", "deadline", "unknown"):
        assert cause in CAUSES
        assert cause in panel["description"]
