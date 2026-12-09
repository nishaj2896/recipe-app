"""The admin serves its built screens behind the same check (ADR-0028 rule 5)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from recipe_app.admin.access import AccessVerifier, Person, Role
from recipe_app.admin.app import create_admin_app
from recipe_app.admin.pages import ASSET_CACHE, PAGE_CSP, add_pages
from recipe_app.admin.store import AdminStore

pytestmark = pytest.mark.anyio

INDEX = "<!doctype html><title>admin</title><div id=root></div>"


class Everyone(AccessVerifier):
    def verify(self, token: str) -> Person:
        return Person("owner@example.com", Role.OWNER)


@pytest.fixture
def screens(tmp_path: Path) -> Path:
    built = tmp_path / "screens"
    (built / "assets").mkdir(parents=True)
    (built / "index.html").write_text(INDEX)
    (built / "assets" / "index-abc123.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("outside")
    return built


def app_for(screens: Path) -> object:
    # The store is never reached by these paths.
    store = cast(AdminStore, object())
    verifier = Everyone("t.cloudflareaccess.com", "a" * 64, {}, print)
    return create_admin_app(store, verifier, screens)


@pytest.fixture
async def client(screens: Path) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app_for(screens)),  # type: ignore[arg-type]
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        yield client


@pytest.mark.parametrize("path", ["/", "/recipes/abc", "/recipes/abc/compare"])
async def test_every_screen_path_gets_the_app_with_a_strict_csp(
    client: AsyncClient, path: str
) -> None:
    response = await client.get(path)
    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["content-security-policy"] == PAGE_CSP
    assert "script-src 'self'" in PAGE_CSP
    assert "'unsafe-inline'" not in PAGE_CSP
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-frame-options"] == "DENY"


async def test_hashed_assets_are_cached_privately(client: AsyncClient) -> None:
    response = await client.get("/assets/index-abc123.js")
    assert response.status_code == 200
    assert response.text == "console.log(1)"
    assert response.headers["cache-control"] == ASSET_CACHE


@pytest.mark.parametrize(
    "path",
    [
        "/assets/missing.js",
        "/assets/../index.html",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/assets/..%2F..%2Fsecret.txt",
        "/favicon.ico",
        "/api/nothing-here",
    ],
)
async def test_nothing_else_is_served(client: AsyncClient, path: str) -> None:
    response = await client.get(path)
    assert response.status_code == 404
    assert "outside" not in response.text
    assert response.headers["cache-control"] == "no-store"


async def test_pages_need_the_access_token(screens: Path) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app_for(screens)),  # type: ignore[arg-type]
        base_url="http://admin",
    ) as anonymous:
        assert (await anonymous.get("/")).status_code == 401
        assert (await anonymous.get("/assets/index-abc123.js")).status_code == 401
        assert (await anonymous.get("/healthz")).status_code == 200
        assert (await anonymous.get("/readyz")).status_code == 200


def test_a_missing_build_stops_the_service(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="no built admin screens"):
        add_pages(FastAPI(), tmp_path)


KEY = b"k" * 43


async def test_only_the_admin_worker_gets_through(screens: Path) -> None:
    """ADR-0028 rule 5: the run.app address serves nothing without the
    Worker's key, before the Access check runs."""
    store = cast(AdminStore, object())
    verifier = Everyone("t.cloudflareaccess.com", "a" * 64, {}, print)
    app = create_admin_app(store, verifier, screens, origin_keys=(KEY,))
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://admin",
        headers={"Cf-Access-Jwt-Assertion": "checked-elsewhere"},
    ) as client:
        for path in ("/", "/recipes/abc", "/api/me", "/assets/index-abc123.js"):
            refused = await client.get(path)
            assert refused.status_code == 403, path
            assert refused.headers["cache-control"] == "no-store"
        wrong = await client.get("/", headers={"X-Origin-Auth": "x" * 43})
        assert wrong.status_code == 403
        assert (await client.get("/healthz")).status_code == 200
        # Cloud Run keeps /healthz for itself on public URLs, so the deploy
        # checks the candidate on /readyz: it must pass without the key too.
        assert (await client.get("/readyz")).status_code == 200
        passed = await client.get("/", headers={"X-Origin-Auth": KEY.decode()})
        assert passed.status_code == 200
        assert passed.text == INDEX

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://admin"
    ) as unsigned:
        keyed = await unsigned.get("/api/me", headers={"X-Origin-Auth": KEY.decode()})
        assert keyed.status_code == 401
