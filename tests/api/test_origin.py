"""The origin lock (ADR-0024 rule 2a): only the Worker's key gets through."""

import logging

import pytest
from fastapi import FastAPI, Request
from httpx import AsyncClient

from recipe_app.api.headers import SECURITY_HEADERS
from recipe_app.api.origin import HEADER, OriginLock, RefusalLog
from recipe_app.api.problems import FORBIDDEN, PROBLEM_MEDIA_TYPE
from tests.apps import AppFactory, client_for

pytestmark = pytest.mark.anyio

KEY = "k" * 40
OLD_KEY = "o" * 40
KEYS = (KEY.encode(),)


async def test_a_request_with_the_key_is_served(make_app: AppFactory) -> None:
    async with client_for(make_app(origin_keys=KEYS)) as client:
        response = await client.get(
            "/api/v1/ingredients", headers={"X-Origin-Auth": KEY}
        )

    assert response.status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="missing"),
        pytest.param({"X-Origin-Auth": ""}, id="empty"),
        pytest.param({"X-Origin-Auth": KEY[:-1]}, id="one-short"),
        pytest.param({"X-Origin-Auth": KEY + "x"}, id="one-long"),
        pytest.param({"X-Origin-Auth": KEY.upper()}, id="wrong-case"),
    ],
)
async def test_a_request_without_the_key_is_refused(
    make_app: AppFactory, headers: dict[str, str]
) -> None:
    async with client_for(make_app(origin_keys=KEYS)) as client:
        response = await client.get("/api/v1/ingredients", headers=headers)

    assert response.status_code == 403
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    body = response.json()
    assert body["type"] == FORBIDDEN
    assert "origin" not in body["detail"].lower()
    for name, value in SECURITY_HEADERS.items():
        assert response.headers.get(name) == value, name


async def test_a_repeated_header_is_refused(make_app: AppFactory) -> None:
    """Two copies can't smuggle a guess past the one that matches."""
    async with client_for(make_app(origin_keys=KEYS)) as client:
        response = await client.get(
            "/api/v1/ingredients",
            headers=[("X-Origin-Auth", KEY), ("X-Origin-Auth", "guess")],
        )

    assert response.status_code == 403


async def test_either_key_works_during_a_rotation(make_app: AppFactory) -> None:
    app = make_app(origin_keys=(KEY.encode(), OLD_KEY.encode()))
    async with client_for(app) as client:
        for key in (KEY, OLD_KEY):
            response = await client.get(
                "/api/v1/ingredients", headers={"X-Origin-Auth": key}
            )
            assert response.status_code == 200


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
async def test_the_probes_need_no_key(make_app: AppFactory, path: str) -> None:
    async with client_for(make_app(origin_keys=KEYS)) as client:
        response = await client.get(path)

    assert response.status_code == 200


async def test_an_unknown_path_is_refused_not_found(make_app: AppFactory) -> None:
    """Without the key, nothing about the routes leaks: not even a 404."""
    async with client_for(make_app(origin_keys=KEYS)) as client:
        response = await client.get("/no-such-route")

    assert response.status_code == 403


async def test_without_keys_the_lock_is_off(client: AsyncClient) -> None:
    response = await client.get("/api/v1/ingredients")

    assert response.status_code == 200


async def test_the_key_never_reaches_the_app() -> None:
    seen: list[str | None] = []
    inner = FastAPI()

    @inner.get("/echo")
    async def echo(request: Request) -> dict[str, str]:
        seen.append(request.headers.get("x-origin-auth"))
        return {}

    async with client_for(OriginLock(inner, KEYS)) as client:  # type: ignore[arg-type]
        response = await client.get("/echo", headers={"X-Origin-Auth": KEY})

    assert response.status_code == 200
    assert seen == [None]


def test_the_lock_needs_a_key() -> None:
    with pytest.raises(ValueError, match="at least one key"):
        OriginLock(FastAPI(), ())


def test_refusals_are_logged_at_most_once_a_minute(
    caplog: pytest.LogCaptureFixture,
) -> None:
    now = [100.0]
    log = RefusalLog(interval=60, clock=lambda: now[0])

    with caplog.at_level(logging.WARNING, logger="recipe_app.api.origin"):
        log.note()
        for _ in range(500):
            now[0] += 0.1
            log.note()
        now[0] = 161.0
        log.note()

    lines = [r.getMessage() for r in caplog.records]
    assert lines == [
        "refused 1 request(s) without a valid origin key since the last report",
        "refused 501 request(s) without a valid origin key since the last report",
    ]


def test_header_name_is_lower_case() -> None:
    """ASGI header names are lower case; the Worker may send any case."""
    assert HEADER.lower() == HEADER
