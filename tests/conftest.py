import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Iterator

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from recipe_app.api.app import DEFAULT_GUARDS, create_app
from recipe_app.api.guards import Guards
from recipe_app.api.readiness import stop_draining
from recipe_app.domain.book import RecipeBook
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.cursor import SigningKeys
from recipe_app.domain.recipe import Recipe
from recipe_app.infra.data import load_catalog, load_recipe_book
from recipe_app.infra.memory import InMemoryRecipeRepository
from recipe_app.services.search import RecipeService
from tests.apps import KEYS, NOW, AppFactory, client_for
from tests.databases import (
    create_database,
    database_server,
    drop_database,
    migrate,
    sync_seed,
)
from tests.domain.factories import DATA_DIR


@pytest.fixture(autouse=True)
def not_draining() -> Iterator[None]:
    """The draining flag belongs to the process (ADR-0014 rule 2), and the
    tests share one: no test may leave it set for the next."""
    stop_draining()
    yield
    stop_draining()


@pytest.fixture(scope="session")
def real_catalog() -> IngredientCatalog:
    return load_catalog(DATA_DIR)


@pytest.fixture(scope="session")
def seed_book(real_catalog: IngredientCatalog) -> RecipeBook:
    return load_recipe_book(real_catalog, DATA_DIR)


@pytest.fixture(scope="session")
def seed(seed_book: RecipeBook) -> tuple[Recipe, ...]:
    return seed_book.recipes


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def make_app(
    real_catalog: IngredientCatalog, seed: tuple[Recipe, ...], seed_book: RecipeBook
) -> AppFactory:
    """An app over the real catalog; pass recipes, keys or a clock to change one."""

    def make(
        *,
        recipes: tuple[Recipe, ...] = seed,
        catalog: IngredientCatalog = real_catalog,
        keys: SigningKeys = KEYS,
        now: int = NOW,
        docs: bool = False,
        guards: Guards = DEFAULT_GUARDS,
        origin_keys: tuple[bytes, ...] = (),
    ) -> FastAPI:
        service = RecipeService(
            catalog=catalog,
            repository=InMemoryRecipeRepository(recipes, seed_book.content),
            keys=keys,
            clock=lambda: now,
        )
        return create_app(
            catalog=catalog,
            service=service,
            docs=docs,
            guards=guards,
            origin_keys=origin_keys,
        )

    return make


@pytest.fixture
async def client(make_app: AppFactory) -> AsyncIterator[AsyncClient]:
    async with client_for(make_app()) as c:
        yield c


@pytest.fixture
def make_empty_database() -> Iterator[Callable[[], str]]:
    """Creates new, empty databases on demand and drops them all after the test."""
    server = database_server()
    created: list[str] = []

    def make() -> str:
        url = create_database(server)
        created.append(url)
        return url

    try:
        yield make
    finally:
        for url in created:
            drop_database(server, url)


@pytest.fixture
def empty_database_url(make_empty_database: Callable[[], str]) -> str:
    """The URL of a new, empty database, dropped after the test."""
    return make_empty_database()


@pytest.fixture
def migrated_database_url(empty_database_url: str) -> str:
    """A new database with every migration applied, dropped after the test."""
    migrate(empty_database_url)
    return empty_database_url


@pytest.fixture(scope="session")
def seeded_database_url(
    real_catalog: IngredientCatalog, seed_book: RecipeBook
) -> Iterator[str]:
    """One migrated database holding the seed, shared by tests that only read it."""
    server = database_server()
    url = create_database(server)
    try:
        migrate(url)
        asyncio.run(sync_seed(url, real_catalog, seed_book.recipes, seed_book.content))
        yield url
    finally:
        drop_database(server, url)


@pytest.fixture
def bare_app_logger() -> Iterator[logging.Logger]:
    """configure_logging changes the root, app and uvicorn loggers; each test
    gets them back as they were."""
    names = ("", "recipe_app", "uvicorn", "uvicorn.access")
    loggers = [logging.getLogger(name) for name in names]
    saved = [(lg.handlers[:], lg.level, lg.propagate, lg.disabled) for lg in loggers]
    app_logger = loggers[1]
    app_logger.setLevel(logging.NOTSET)
    yield app_logger
    for lg, (handlers, level, propagate, disabled) in zip(loggers, saved, strict=True):
        lg.handlers[:] = handlers
        lg.setLevel(level)
        lg.propagate = propagate
        lg.disabled = disabled
