"""The app factory and the composition root."""

import hashlib
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.telemetry import TelemetryConfig
from opentelemetry.sdk.trace import TracerProvider
from pydantic import BaseModel
from sqlalchemy import select
from starlette.types import ASGIApp

from recipe_app.api import presenters
from recipe_app.api.access import RequestContext, log_unfinished_requests
from recipe_app.api.app_config import load_app_config
from recipe_app.api.catalog_watch import CatalogWatch
from recipe_app.api.guards import ConcurrencyLimit, Guards, RequestDeadline
from recipe_app.api.headers import DOCS_PAGES, SecurityHeaders
from recipe_app.api.labels import load_labels
from recipe_app.api.limits import BodySizeLimit
from recipe_app.api.metrics import Metrics, MetricsServer
from recipe_app.api.origin import OriginLock
from recipe_app.api.photos import PhotoLinks
from recipe_app.api.problems import problem_media_types, register_problem_handlers
from recipe_app.api.routes import CachedBody, health_router, router
from recipe_app.api.tracing import ServerSpans
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.infra.catalog_store import read_catalog
from recipe_app.infra.config import ApiSettings
from recipe_app.infra.database import create_engine, pool_status
from recipe_app.infra.logs import configure_logging
from recipe_app.infra.postgres import PostgresRecipeRepository
from recipe_app.infra.tables import catalog_state
from recipe_app.infra.tracing import (
    instrument_engine,
    shut_down,
    tracer_provider,
)
from recipe_app.services.search import RecipeService

logger = logging.getLogger(__name__)

API_VERSION = "1.0.0"
# Photos on the photo host (ADR-0021 rule 5).
PHOTO_HOST = PhotoLinks()
DEFAULT_GUARDS = Guards()


Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


@dataclass(frozen=True, slots=True)
class Tracing:
    """Where server spans go, and whether to trust incoming trace context."""

    provider: TracerProvider
    trust_incoming: bool = False


# FastAPI's own telemetry wakes as soon as any OpenTelemetry provider exists,
# and records raw paths, query strings and the input of failed validations
# (ADR-0014 rule 5).
NO_FASTAPI_TELEMETRY: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
}


def create_app(
    *,
    catalog: IngredientCatalog,
    service: RecipeService,
    docs: bool = False,
    guards: Guards = DEFAULT_GUARDS,
    tracing: Tracing | None = None,
    photos: PhotoLinks = PHOTO_HOST,
    origin_keys: tuple[bytes, ...] = (),
) -> FastAPI:
    """Build the app around ready parts; tests call this with their own."""
    app = _new_app(docs=docs, guards=guards, tracing=tracing, origin_keys=origin_keys)
    _serve(app, catalog, service, photos)
    return app


def openapi_schema() -> dict[str, Any]:
    """The API's OpenAPI document; the web app generates its types from it.

    Built whether or not the app serves it: `recipe-app openapi` needs it in CI.
    """
    return _new_app().openapi()


def _new_app(
    lifespan: Lifespan | None = None,
    *,
    docs: bool = False,
    guards: Guards = DEFAULT_GUARDS,
    tracing: Tracing | None = None,
    origin_keys: tuple[bytes, ...] = (),
) -> FastAPI:
    app = FastAPI(
        title="Stovekin",
        version=API_VERSION,
        description=(
            "Recipes you can cook from what's in your kitchen. Clients must "
            "ignore response fields they don't recognise."
        ),
        debug=False,
        # No route ends in a slash, and a redirect would name this pod's own
        # host and scheme, not the load balancer's: a stray slash is a 404.
        redirect_slashes=False,
        lifespan=lifespan,
        # Off in production (API_DOCS): the schema maps every route and error.
        openapi_url="/openapi.json" if docs else None,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        telemetry=NO_FASTAPI_TELEMETRY,
    )
    app.add_middleware(BodySizeLimit)
    app.state.metrics = Metrics()
    app.state.retry_after = guards.retry_after
    _wrap_stack(app, docs=docs, guards=guards, tracing=tracing, origin_keys=origin_keys)
    register_problem_handlers(app)
    app.include_router(router)
    app.include_router(health_router)
    _document_problems(app)
    return app


def _wrap_stack(
    app: FastAPI,
    *,
    docs: bool,
    guards: Guards,
    tracing: Tracing | None,
    origin_keys: tuple[bytes, ...],
) -> None:
    """Wrap the whole stack, outside Starlette's error middleware, which
    add_middleware would sit inside. From the outside in:

    - OriginLock, when keys are set (ADR-0024 rule 2a): a request without the
      Worker's key is refused before it is logged, traced or counted.

    - RequestContext: its ID is set before anything logs, and its access line
      times the whole response, 503s from the guards included.
    - SecurityHeaders: every response carries them, the 500 and 503s too.
    - ConcurrencyLimit, then RequestDeadline (ADR-0013 rule 7): a shed request
      never starts its deadline, and the deadline covers the error handlers.
    """
    build = app.build_middleware_stack
    spans = (
        None
        if tracing is None
        else ServerSpans(tracing.provider, trust_incoming=tracing.trust_incoming)
    )

    def build_middleware_stack() -> ASGIApp:
        timed = RequestDeadline(build(), guards.request_timeout, guards.retry_after)
        limited = ConcurrencyLimit(
            timed, guards.max_in_flight, guards.retry_after, app.router.routes
        )
        secured = SecurityHeaders(limited, DOCS_PAGES if docs else frozenset())
        context = RequestContext(secured, app.state.metrics, spans)
        return OriginLock(context, origin_keys) if origin_keys else context

    app.build_middleware_stack = build_middleware_stack  # type: ignore[method-assign]


def _serve(
    app: FastAPI,
    catalog: IngredientCatalog,
    service: RecipeService,
    photos: PhotoLinks,
) -> None:
    """Hand the routes what they read from app.state."""
    app.state.service = service
    app.state.photos = photos
    app.state.metrics.serve_catalog(catalog.content_hash)
    app.state.ingredients_body = _cache(
        presenters.ingredients_response(catalog, photos)
    )
    app.state.staples_body = _cache(presenters.staples_response(catalog))
    app.state.app_config_body = _cache(
        presenters.app_config_response(load_app_config())
    )
    app.state.labels_body = _cache(presenters.labels_response(load_labels()))


def _document_problems(app: FastAPI) -> None:
    build = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            app.openapi_schema = problem_media_types(build())
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]


def build_app() -> FastAPI:
    """Read the settings now and the database at startup; refuse to start on
    any problem (ADR-0005 rule 7).

    Run with `uvicorn --factory recipe_app.api.app:build_app`. Settings fail
    here, before the server binds; a missing or unsynced database fails the
    lifespan startup, which stops uvicorn the same way.
    """
    settings = ApiSettings.from_env()
    configure_logging(settings.log_level, settings.log_format)
    logger.info(
        "starting with %s",
        ", ".join(f"{name}={value}" for name, value in settings.summary().items()),
    )
    keys = settings.signing_keys
    url = settings.url
    docs = settings.api_docs
    metrics_port = settings.metrics_port
    photos = PhotoLinks(settings.media_url)
    provider = tracer_provider(settings.tracing)
    tracing = (
        None
        if provider is None
        else Tracing(provider, trust_incoming=settings.trust_incoming)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        metrics: Metrics = app.state.metrics
        # Bound before anything else: a taken port fails the start at once,
        # and a slow start can be watched (ADR-0014 rule 3).
        metrics_server = MetricsServer.start(metrics, settings.host, metrics_port)
        app.state.metrics_server = metrics_server
        logger.info("metrics on port %d", metrics_server.port)
        # One pool per process, opened and closed with the app.
        engine = create_engine(url, settings.engine_limits)
        metrics.watch_pool(lambda: pool_status(engine))
        if provider is not None:
            instrument_engine(engine, provider)
        try:

            async def load() -> str:
                catalog = await read_catalog(engine)
                logger.info(
                    "loaded catalog %s with %d ingredients from the database",
                    catalog.content_hash,
                    len(catalog.by_id),
                )
                service = RecipeService(
                    catalog=catalog,
                    repository=await PostgresRecipeRepository.open(engine, catalog),
                    keys=keys,
                    clock=lambda: int(time.time()),
                )
                _serve(app, catalog, service, photos)
                return catalog.content_hash

            async def read_hash() -> str | None:
                async with engine.connect() as connection:
                    return await connection.scalar(select(catalog_state.c.content_hash))

            app.state.catalog_watch = CatalogWatch(await load(), read_hash, load)
            yield
        finally:
            log_unfinished_requests()
            await engine.dispose()
            metrics_server.stop()
            if provider is not None:
                await shut_down(provider)

    guards = Guards(
        request_timeout=settings.request_timeout,
        max_in_flight=settings.max_in_flight,
        retry_after=settings.retry_after_seconds,
    )
    return _new_app(
        lifespan,
        docs=docs,
        guards=guards,
        tracing=tracing,
        origin_keys=settings.origin_keys,
    )


def _cache(model: BaseModel) -> CachedBody:
    # Field order is fixed by the model and the lists are sorted, so the
    # same catalog always gives the same bytes and the same ETag.
    body = model.model_dump_json().encode()
    return CachedBody(body=body, etag=f'"sha256-{hashlib.sha256(body).hexdigest()}"')
