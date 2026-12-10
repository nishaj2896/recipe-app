"""The publisher's check that its build is the one serving the API."""

from collections.abc import Mapping
from typing import Any

import pytest

from recipe_app.infra.serving import (
    LATEST,
    RUN_API,
    NotServingError,
    check_serving,
    metadata_fetch,
)

SERVICE = "projects/p/locations/asia-southeast1/services/recipe-api"
IMAGE = "asia-southeast1-docker.pkg.dev/p/r/recipe-api@sha256:" + "a" * 64
OTHER = "asia-southeast1-docker.pkg.dev/p/r/recipe-api@sha256:" + "b" * 64


def fake(
    statuses: list[dict[str, Any]],
    *,
    created: str = "recipe-api-00042-abc",
    ready: str = "recipe-api-00042-abc",
    images: Mapping[str, str] | None = None,
) -> Any:
    images = images or {"recipe-api-00042-abc": IMAGE}

    def fetch(url: str) -> Mapping[str, Any]:
        if url == RUN_API + SERVICE:
            return {
                "trafficStatuses": statuses,
                "latestCreatedRevision": f"{SERVICE}/revisions/{created}",
                "latestReadyRevision": f"{SERVICE}/revisions/{ready}",
            }
        name = url.rsplit("/", 1)[-1]
        return {"containers": [{"image": images[name]}]}

    return fetch


def test_the_same_build_serving_all_traffic_passes() -> None:
    fetch = fake([{"revision": "recipe-api-00042-abc", "percent": 100}])
    assert check_serving(fetch, SERVICE, IMAGE) == "recipe-api-00042-abc"


def test_latest_traffic_reads_the_latest_ready_revision() -> None:
    fetch = fake([{"type": LATEST, "percent": 100}])
    assert check_serving(fetch, SERVICE, IMAGE) == "recipe-api-00042-abc"


def test_a_candidate_waiting_at_no_traffic_is_a_rollout() -> None:
    fetch = fake(
        [
            {"revision": "recipe-api-00042-abc", "percent": 100},
            {"revision": "recipe-api-00043-def", "percent": 0, "tag": "candidate"},
        ],
        created="recipe-api-00043-def",
    )
    with pytest.raises(NotServingError, match="rolling out"):
        check_serving(fetch, SERVICE, IMAGE)


def test_split_traffic_is_refused() -> None:
    fetch = fake(
        [
            {"revision": "recipe-api-00042-abc", "percent": 90},
            {"revision": "recipe-api-00041-xyz", "percent": 10},
        ]
    )
    with pytest.raises(NotServingError, match="single revision"):
        check_serving(fetch, SERVICE, IMAGE)


def test_another_build_serving_is_refused() -> None:
    fetch = fake(
        [{"revision": "recipe-api-00042-abc", "percent": 100}],
        images={"recipe-api-00042-abc": OTHER},
    )
    with pytest.raises(NotServingError, match="another build"):
        check_serving(fetch, SERVICE, IMAGE)


def test_only_the_cloud_run_api_is_fetched() -> None:
    with pytest.raises(ValueError, match="only the Cloud Run Admin API"):
        metadata_fetch("file:///etc/passwd")


def test_only_a_job_name_is_accepted_as_the_publisher_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic import ValidationError

    from recipe_app.admin.settings import AdminSettings

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h/d")
    monkeypatch.setenv("ACCESS_TEAM_DOMAIN", "team.cloudflareaccess.com")
    monkeypatch.setenv("ACCESS_AUDIENCE", "a" * 64)
    monkeypatch.setenv("ADMIN_ROLES", '{"owner@example.com": "owner"}')
    monkeypatch.setenv("ADMIN_ORIGIN_AUTH_KEYS", "k" * 43)
    monkeypatch.setenv(
        "ADMIN_PUBLISHER_JOB",
        "projects/p-1/locations/asia-southeast1/jobs/recipe-publisher",
    )
    assert AdminSettings.from_env().publisher_job is not None
    monkeypatch.setenv("ADMIN_PUBLISHER_JOB", "https://evil.example/jobs/x")
    with pytest.raises((ValidationError, ValueError)):
        AdminSettings.from_env()


def test_the_same_digest_spelled_differently_passes() -> None:
    tagged = "asia-southeast1-docker.pkg.dev/p/r/recipe-api:abc123"
    fetch = fake(
        [{"revision": "recipe-api-00042-abc", "percent": 100}],
        images={"recipe-api-00042-abc": tagged},
    )
    inner = fetch

    def with_status(url: str) -> Mapping[str, Any]:
        found = dict(inner(url))
        if "containers" in found:
            found["containerStatuses"] = [
                {"name": "api", "imageDigest": IMAGE.split("@")[1]}
            ]
        return found

    assert check_serving(with_status, SERVICE, IMAGE) == "recipe-api-00042-abc"


def test_another_resolved_digest_is_refused_and_named() -> None:
    def fetch(url: str) -> Mapping[str, Any]:
        found = dict(fake([{"revision": "recipe-api-00042-abc", "percent": 100}])(url))
        if "containers" in found:
            found["containerStatuses"] = [{"imageDigest": OTHER.split("@")[1]}]
        return found

    with pytest.raises(NotServingError, match="serving sha256:bbbb"):
        check_serving(fetch, SERVICE, IMAGE)


def test_a_publisher_image_without_a_digest_is_refused() -> None:
    fetch = fake([{"revision": "recipe-api-00042-abc", "percent": 100}])
    with pytest.raises(NotServingError, match="no digest"):
        check_serving(
            fetch, SERVICE, "asia-southeast1-docker.pkg.dev/p/r/recipe-api:latest"
        )
