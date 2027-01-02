"""The lazy catalog check (ADR-0028 rule 6), without a database."""

import pytest

from recipe_app.api.catalog_watch import CatalogWatch

pytestmark = pytest.mark.anyio


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_it_checks_at_most_once_per_interval_and_reloads_on_a_new_hash() -> None:
    clock = Clock()
    stored = ["a"]
    reads: list[str] = []
    reloads: list[str] = []

    async def read_hash() -> str | None:
        reads.append(stored[0])
        return stored[0]

    async def reload() -> str:
        reloads.append(stored[0])
        return stored[0]

    watch = CatalogWatch("a", read_hash, reload, every=15, clock=clock)
    await watch.fresh()
    assert reads == []  # just loaded: no check yet
    clock.now += 15
    await watch.fresh()
    await watch.fresh()
    assert reads == ["a"]
    assert reloads == []

    stored[0] = "b"
    clock.now += 14
    await watch.fresh()
    assert reloads == []
    clock.now += 1
    await watch.fresh()
    assert reloads == ["b"]
    assert watch.served_hash == "b"


async def test_a_failed_check_keeps_the_catalog_and_waits_an_interval() -> None:
    clock = Clock()
    calls = 0

    async def read_hash() -> str | None:
        nonlocal calls
        calls += 1
        raise ConnectionError("database asleep")

    async def reload() -> str:
        raise AssertionError("no reload")

    watch = CatalogWatch("a", read_hash, reload, every=15, clock=clock)
    clock.now += 15
    await watch.fresh()
    await watch.fresh()
    assert calls == 1
    assert watch.served_hash == "a"
