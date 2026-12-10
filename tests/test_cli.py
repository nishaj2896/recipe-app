import asyncio
import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from recipe_app.api.server import DrainingServer
from recipe_app.cli import main
from recipe_app.domain.recipe import Recipe
from recipe_app.infra.database import create_engine
from recipe_app.infra.tables import catalog_state
from tests.domain.factories import DATA_DIR

REPO_ROOT = Path(__file__).parents[1]
KEYS = json.dumps({"a": "a" * 43})


def test_db_sync_loads_the_data_files(
    migrated_database_url: str,
    seed: tuple[Recipe, ...],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", migrated_database_url)
    monkeypatch.setenv("RECIPE_APP_DATA_DIR", str(DATA_DIR))

    assert main(["db", "sync"]) == 0
    out = capsys.readouterr().out
    assert f"{len(seed)} recipes" in out
    assert "check passed" in out


def test_db_sync_records_the_commit_it_synced_from(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-0028 rule 7: the nightly check compares a dump with the deployed data."""
    monkeypatch.setenv("DATABASE_URL", migrated_database_url)
    monkeypatch.setenv("RECIPE_APP_DATA_DIR", str(DATA_DIR))

    for revision, stored in (("a" * 40, "a" * 40), ("unknown", None)):
        monkeypatch.setenv("RECIPE_APP_REVISION", revision)
        assert main(["db", "sync"]) == 0
        assert asyncio.run(data_revision(migrated_database_url)) == stored


async def data_revision(url: str) -> str | None:
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(select(catalog_state.c.data_revision))
    finally:
        await engine.dispose()


def test_db_check_fails_when_data_differs_from_the_database(
    migrated_database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """ADR-0028 phase 1: the database must give back data/ byte for byte."""
    monkeypatch.setenv("DATABASE_URL", migrated_database_url)
    monkeypatch.setenv("RECIPE_APP_DATA_DIR", str(DATA_DIR))
    assert main(["db", "sync"]) == 0

    copy = tmp_path / "data"
    shutil.copytree(DATA_DIR, copy)
    first = sorted((copy / "recipes").glob("*.toml"))[0]
    first.write_text(first.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    monkeypatch.setenv("RECIPE_APP_DATA_DIR", str(copy))
    capsys.readouterr()

    assert main(["db", "check"]) == 1
    err = capsys.readouterr().err
    assert f"recipes/{first.name}: differs from the database export" in err
    assert "check failed: 1 differences" in err


@pytest.mark.usefixtures("bare_app_logger")
def test_db_migrate_applies_every_migration_and_can_run_again(
    empty_database_url: str,
    seed: tuple[Recipe, ...],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """ADR-0015 rule 6: the image migrates with no shell. A second run is a
    no-op, so compose can run it on every start."""
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.setenv("DATABASE_URL", empty_database_url)
    monkeypatch.setenv("RECIPE_APP_DATA_DIR", str(DATA_DIR))

    assert main(["db", "migrate"]) == 0
    assert main(["db", "migrate"]) == 0
    assert main(["db", "sync"]) == 0
    assert f"{len(seed)} recipes" in capsys.readouterr().out


def test_db_migrate_without_a_database_url_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main(["db", "migrate"]) == 1
    assert "DATABASE_URL must be set" in capsys.readouterr().err


def test_db_migrate_outside_the_app_directory_exits_1(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/app")

    assert main(["db", "migrate"]) == 1
    assert "alembic.ini not found" in capsys.readouterr().err


def test_db_sync_without_a_database_url_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main(["db", "sync"]) == 1
    assert "DATABASE_URL must be set" in capsys.readouterr().err


def test_openapi_prints_the_document_the_web_app_is_built_from(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No settings or database needed: CI runs it to check web/'s types."""
    assert main(["openapi"]) == 0

    document = json.loads(capsys.readouterr().out)
    assert "/api/v1/recipes/search" in document["paths"]
    assert "RecipeCard" in document["components"]["schemas"]


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[DrainingServer]:
    """Every server `serve` runs, with run() replaced by a no-op that marks
    it started."""
    servers: list[DrainingServer] = []

    def run(self: DrainingServer, sockets: object = None) -> None:
        servers.append(self)
        self.started = True

    monkeypatch.setattr(DrainingServer, "run", run)
    return servers


@pytest.mark.usefixtures("bare_app_logger")
def test_serve_runs_uvicorn_with_the_limits_from_the_settings(
    monkeypatch: pytest.MonkeyPatch, served: list[DrainingServer]
) -> None:
    """ADR-0013 rule 7: one worker, our logging, the drain and keep-alive;
    ADR-0014 rule 2: the readiness hold before the drain."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/app")
    monkeypatch.setenv("CURSOR_SIGNING_KEYS", KEYS)
    monkeypatch.setenv("CURSOR_ACTIVE_KID", "a")
    monkeypatch.setenv("SHUTDOWN_GRACE_SECONDS", "12")
    monkeypatch.setenv("READINESS_DRAIN_SECONDS", "7")
    monkeypatch.setenv("API_PORT", "9001")

    assert main(["serve"]) == 0
    [server] = served
    config = server.config
    assert (config.app, config.factory) == ("recipe_app.api.app:build_app", True)
    assert (config.host, config.port, config.workers) == ("127.0.0.1", 9001, 1)
    assert (config.log_config, config.access_log) == (None, False)
    assert config.timeout_graceful_shutdown == 12
    assert config.timeout_keep_alive == 75
    assert server.drain_seconds == 7


@pytest.mark.usefixtures("bare_app_logger")
def test_serve_exits_3_when_the_app_fails_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As uvicorn.run does: a lifespan that fails stops the process with 3."""
    monkeypatch.setattr(DrainingServer, "run", lambda self, sockets=None: None)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/app")
    monkeypatch.setenv("CURSOR_SIGNING_KEYS", KEYS)
    monkeypatch.setenv("CURSOR_ACTIVE_KID", "a")

    with pytest.raises(SystemExit) as stopped:
        main(["serve"])

    assert stopped.value.code == 3


def test_serve_without_settings_exits_1_before_listening(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(DrainingServer, "run", pytest.fail)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main([]) == 1
    assert "DATABASE_URL must be set" in capsys.readouterr().err


def test_admin_without_its_settings_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR-0028 rule 4: the admin never starts without its Access settings."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/app")
    names = (
        "ACCESS_TEAM_DOMAIN",
        "ACCESS_AUDIENCE",
        "ADMIN_ROLES",
        "ADMIN_ORIGIN_AUTH_KEYS",
    )
    for name in names:
        monkeypatch.delenv(name, raising=False)

    assert main(["admin"]) == 1
    err = capsys.readouterr().err
    for name in names:
        assert name in err


def test_admin_refuses_a_bad_role_list_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/app")
    monkeypatch.setenv("ACCESS_TEAM_DOMAIN", "stovekin.cloudflareaccess.com")
    monkeypatch.setenv("ACCESS_AUDIENCE", "a" * 64)
    monkeypatch.setenv("ADMIN_ROLES", '{"private@example.com": "admin"}')
    monkeypatch.setenv("ADMIN_ORIGIN_AUTH_KEYS", "k" * 43)

    assert main(["admin"]) == 1
    err = capsys.readouterr().err
    assert "ADMIN_ROLES" in err
    assert "private@example.com" not in err


def test_admin_refuses_a_weak_origin_key_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/app")
    monkeypatch.setenv("ACCESS_TEAM_DOMAIN", "stovekin.cloudflareaccess.com")
    monkeypatch.setenv("ACCESS_AUDIENCE", "a" * 64)
    monkeypatch.setenv("ADMIN_ROLES", '{"owner@example.com": "owner"}')
    monkeypatch.setenv("ADMIN_ORIGIN_AUTH_KEYS", "short-secret")

    assert main(["admin"]) == 1
    err = capsys.readouterr().err
    assert "ADMIN_ORIGIN_AUTH_KEYS" in err
    assert "short-secret" not in err


def test_publish_without_a_database_url_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main(["publish"]) == 1
    assert "DATABASE_URL" in capsys.readouterr().err


def test_publish_with_nothing_pending_handles_nothing(
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", migrated_database_url)
    monkeypatch.setenv("PUBLISHER_LOCAL", "1")

    assert main(["publish"]) == 0
    assert "0 publish request(s) handled" in capsys.readouterr().out


@pytest.mark.parametrize("environment", ["production", ""])
def test_publish_without_its_settings_refuses(
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    environment: str,
) -> None:
    """Fails closed: a missing setting refuses, whatever the environment says."""
    monkeypatch.setenv("DATABASE_URL", migrated_database_url)
    monkeypatch.setenv("RECIPE_APP_ENVIRONMENT", environment)
    monkeypatch.delenv("PUBLISHER_LOCAL", raising=False)
    monkeypatch.delenv("PUBLISHER_IMAGE", raising=False)

    assert main(["publish"]) == 1
    assert "PUBLISHER_IMAGE" in capsys.readouterr().err


def test_publish_local_is_refused_in_production(
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", migrated_database_url)
    monkeypatch.setenv("RECIPE_APP_ENVIRONMENT", "production")
    monkeypatch.setenv("PUBLISHER_LOCAL", "1")

    assert main(["publish"]) == 1
    assert "PUBLISHER_LOCAL" in capsys.readouterr().err


def test_db_export_writes_back_the_data_files_byte_for_byte(
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("DATABASE_URL", migrated_database_url)
    monkeypatch.setenv("RECIPE_APP_DATA_DIR", str(DATA_DIR))
    assert main(["db", "sync"]) == 0

    assert main(["db", "export", str(tmp_path)]) == 0

    written = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*.toml"))
    assert written
    for path in written:
        assert (tmp_path / path).read_bytes() == (DATA_DIR / path).read_bytes(), path


def test_db_export_needs_an_existing_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/x")

    assert main(["db", "export", str(tmp_path / "missing")]) == 1
    assert "is not a directory" in capsys.readouterr().err
