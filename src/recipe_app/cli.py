"""The `recipe-app` command: `serve` (or no arguments) serves the API;
`db migrate` applies the migrations; `db sync` loads data; `openapi` prints
the API's OpenAPI document; `admin` serves the recipe admin; `publish` runs
the recipe publisher.
"""

import argparse
import asyncio
import contextlib
import json
import os
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from recipe_app.domain.catalog import CatalogError
from recipe_app.domain.recipe import RecipeError
from recipe_app.infra.authoring import compare_with_files
from recipe_app.infra.canonical_toml import CanonicalError
from recipe_app.infra.config import (
    ApiSettings,
    ConfigError,
    DatabaseSettings,
    SyncSettings,
)
from recipe_app.infra.data import load_catalog, load_nutrition, load_recipe_book
from recipe_app.infra.database import create_engine
from recipe_app.infra.documents import load_documents
from recipe_app.infra.logs import configure_logging
from recipe_app.infra.sync import SyncError, recipes_source, sync

# uvicorn's exit code when the app fails to start.
STARTUP_FAILURE = 3
# Looked up from the working directory, as the `alembic` command does: the
# repo root in development, /app in the image.
ALEMBIC_INI = Path("alembic.ini")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="recipe-app")
    commands = parser.add_subparsers(dest="command")
    db = commands.add_parser("db", help="manage the database")
    db_commands = db.add_subparsers(dest="db_command", required=True)
    db_commands.add_parser(
        "migrate",
        help="apply every migration not yet applied (needs DATABASE_URL)",
    )
    db_commands.add_parser(
        "sync",
        help="load data/*.toml into the database, then check it (needs DATABASE_URL)",
    )
    db_commands.add_parser(
        "check",
        help="compare what the database publishes with data/ (needs DATABASE_URL)",
    )
    export = db_commands.add_parser(
        "export",
        help="write what the database publishes as data files (needs DATABASE_URL)",
    )
    export.add_argument("directory", type=Path, help="where data/ goes; must exist")
    commands.add_parser(
        "serve", help="serve the API with the limits from the settings (the default)"
    )
    commands.add_parser("openapi", help="print the OpenAPI document as JSON")
    commands.add_parser(
        "admin",
        help="serve the recipe admin behind Cloudflare Access (ADR-0028 rule 4)",
    )
    commands.add_parser(
        "publish",
        help="check and publish every pending publish request (needs DATABASE_URL)",
    )
    args = parser.parse_args(argv)

    if args.command in (None, "serve"):
        try:
            _serve()
        except ConfigError as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    if args.command == "admin":
        try:
            _serve_admin()
        except ConfigError as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    if args.command == "openapi":
        _print_openapi()
        return 0
    if args.command == "publish":
        try:
            return asyncio.run(_publish())
        except ConfigError as error:
            print(error, file=sys.stderr)
            return 1
    if args.db_command == "migrate":
        try:
            return _migrate()
        except ConfigError as error:
            print(error, file=sys.stderr)
            return 1
    if args.db_command == "export":
        try:
            return _export(args.directory)
        except (ConfigError, CanonicalError) as error:
            print(error, file=sys.stderr)
            return 1
    try:
        return asyncio.run(_check() if args.db_command == "check" else _sync())
    except (ConfigError, CatalogError, RecipeError, SyncError, CanonicalError) as error:
        print(error, file=sys.stderr)
        return 1


async def _publish() -> int:
    """The recipe-publisher job (ADR-0028 rule 4): every pending request, in
    order. A refused request is an outcome, recorded on it, not a failure.

    In production it publishes only while its build is the one serving the
    API (PUBLISHER_IMAGE, PUBLISHER_API_SERVICE; infra.serving), and starts
    the after-publish backup (PUBLISHER_GITHUB_TOKEN; infra.github).
    """
    from functools import partial

    from recipe_app.infra.github import start_backup
    from recipe_app.infra.serving import NotServingError, check_serving, metadata_fetch
    from recipe_app.publisher import publish_pending

    settings = DatabaseSettings.from_env()
    configure_logging("INFO", "json")
    image = os.environ.get("PUBLISHER_IMAGE", "")
    service = os.environ.get("PUBLISHER_API_SERVICE", "")
    token = os.environ.get("PUBLISHER_GITHUB_TOKEN", "")
    # Fails closed: a job missing its settings refuses rather than publish
    # with no serving check and no backup. Only a deliberate local run, on a
    # database of its own, may go without them.
    local = os.environ.get("PUBLISHER_LOCAL") == "1"
    if not local and not (image and service and token):
        print(
            "PUBLISHER_IMAGE, PUBLISHER_API_SERVICE and PUBLISHER_GITHUB_TOKEN "
            "must be set (PUBLISHER_LOCAL=1 skips them, for a local database only)",
            file=sys.stderr,
        )
        return 1
    if local and os.environ.get("RECIPE_APP_ENVIRONMENT") == "production":
        print("PUBLISHER_LOCAL can't be used in production", file=sys.stderr)
        return 1
    guard = None if local else partial(check_serving, metadata_fetch, service, image)
    after = None if local else partial(start_backup, token)
    engine = create_engine(settings.url)
    try:
        outcomes = await publish_pending(engine, guard, after)
    except NotServingError as error:
        print(f"not publishing now: {error}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()
    for outcome in outcomes:
        print(f"{outcome.request}: {outcome.message}")
    print(f"{len(outcomes)} publish request(s) handled")
    return 0


def _print_openapi() -> None:
    from recipe_app.api.app import openapi_schema

    print(json.dumps(openapi_schema(), indent=2, sort_keys=True))


def _serve_admin() -> None:
    """The admin on uvicorn. Checks the settings first, so a mistake exits 1."""
    import uvicorn

    from recipe_app.admin.settings import AdminSettings

    settings = AdminSettings.from_env()
    configure_logging(settings.log_level, settings.log_format)
    with contextlib.suppress(KeyboardInterrupt):
        uvicorn.run(
            "recipe_app.admin.app:build_admin_app",
            factory=True,
            host=settings.host,
            port=settings.port,
            workers=1,
            log_config=None,
            access_log=False,
            timeout_graceful_shutdown=10,
        )


def _serve() -> None:
    """uvicorn with every limit from ApiSettings (ADR-0013 rule 7), holding
    the first SIGTERM for the readiness delay (ADR-0014 rule 2).

    uvicorn's own logging config is skipped: configure_logging owns every
    handler, so the server's lines are JSON from its first one.
    """
    import uvicorn

    from recipe_app.api.server import DrainingServer

    settings = ApiSettings.from_env()
    configure_logging(settings.log_level, settings.log_format)
    config = uvicorn.Config(
        "recipe_app.api.app:build_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        workers=1,
        log_config=None,
        access_log=False,
        # After SIGTERM and the readiness delay, in-flight requests get this
        # long; then the server closes them and exits. Kubernetes kills at
        # 30 s by default (ADR-0014 rule 2 has the whole budget).
        timeout_graceful_shutdown=settings.shutdown_grace,
        # Longer than a load balancer's idle timeout (60 s on most), so the
        # balancer, not the app, closes an idle connection. The other way
        # round, it can send a request on a connection the app is closing and
        # answer the client 502.
        timeout_keep_alive=settings.keep_alive,
    )
    server = DrainingServer(config, settings.readiness_drain)
    with contextlib.suppress(KeyboardInterrupt):
        server.run()
    if not server.started:
        # What uvicorn.run does: the app failed to start (ADR-0005 rule 7).
        sys.exit(STARTUP_FAILURE)


def _migrate() -> int:
    """`alembic upgrade head` without the `alembic` script, so the image runs
    it with no shell and no second entry point (ADR-0015 rule 6). Migrations
    stay a separate step from serving (ADR-0005)."""
    from alembic import command
    from alembic.config import Config

    settings = DatabaseSettings.from_env()
    if not ALEMBIC_INI.is_file():
        print(
            f"{ALEMBIC_INI} not found; run from the directory that holds it",
            file=sys.stderr,
        )
        return 1
    config = Config(ALEMBIC_INI)
    config.attributes["url"] = settings.url
    command.upgrade(config, "head")
    print("migrated to head")
    return 0


async def _sync() -> int:
    settings = SyncSettings.from_env()
    catalog = load_catalog(settings.data_dir)
    book = load_recipe_book(catalog, settings.data_dir)

    engine = create_engine(settings.url)
    try:
        report = await sync(
            engine,
            catalog,
            book.recipes,
            now=datetime.now(UTC),
            content=book.content,
            documents=load_documents(settings.data_dir),
            revision=_revision(),
            nutrition=load_nutrition(settings.data_dir),
        )
    finally:
        await engine.dispose()
    print(
        f"synced {report.categories} categories, {report.ingredients} ingredients "
        f"and {report.recipes} recipes (catalog {report.content_hash[:12]}); "
        f"new versions: {report.new_recipe_versions} recipes, "
        f"{report.new_ingredient_versions} ingredients; "
        f"recipes from {_SOURCE_NAMES.get(report.recipes_source, 'data/')}"
    )
    # A separate read of the committed state: the deploy's sync job fails if
    # the database can't give the files back (ADR-0028 phase 1).
    return await _check()


_SOURCE_NAMES = {"git": "data/", "database": "the database"}


def _revision() -> str | None:
    """The commit the image was built from (Dockerfile); None outside an image."""
    from recipe_app.api.metrics import REVISION_VARIABLE

    value = os.environ.get(REVISION_VARIABLE, "")
    return value if re.fullmatch(r"[0-9a-f]{40}", value) else None


def _export(directory: Path) -> int:
    """The private mirror's files (ADR-0028 rule 7): what the database
    publishes, in the canonical layout of data/, written over `directory`."""
    if not directory.is_dir():
        print(f"{directory} is not a directory", file=sys.stderr)
        return 1
    files = asyncio.run(_published_files())
    for path, text in sorted(files.items()):
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    print(f"wrote {len(files)} files")
    return 0


async def _published_files() -> dict[str, str]:
    from recipe_app.infra.authoring import read_published
    from recipe_app.infra.documents import export_files

    settings = DatabaseSettings.from_env()
    engine = create_engine(settings.url)
    try:
        async with engine.connect() as connection:
            await connection.execution_options(isolation_level="REPEATABLE READ")
            return export_files(await read_published(connection))
    finally:
        await engine.dispose()


async def _check() -> int:
    settings = SyncSettings.from_env()
    engine = create_engine(settings.url)
    try:
        async with engine.connect() as connection:
            source = await recipes_source(connection)
            problems = await compare_with_files(
                connection, settings.data_dir, recipes=source == "git"
            )
    finally:
        await engine.dispose()
    for problem in problems[:50]:
        print(problem, file=sys.stderr)
    if problems:
        print(f"check failed: {len(problems)} differences", file=sys.stderr)
        return 1
    if source == "git":
        print("check passed: the database gives back data/ byte for byte")
    else:
        print(
            "check passed: the database gives back data/'s catalog byte for byte "
            "(recipes live in the database)"
        )
    return 0
