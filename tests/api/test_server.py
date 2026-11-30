"""The readiness hold in front of uvicorn's drain (ADR-0014 rule 2).

The subprocess tests in tests/chaos/test_shutdown.py prove it end to end;
these pin each branch of handle_exit without a real server.
"""

import asyncio
import signal
from collections.abc import Iterator

import pytest
import uvicorn

from recipe_app.api.readiness import draining, stop_draining
from recipe_app.api.server import DrainingServer

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def fresh_drain() -> Iterator[None]:
    stop_draining()
    yield
    stop_draining()


def make_server(drain_seconds: int) -> DrainingServer:
    server = DrainingServer(uvicorn.Config("tests:nothing"), drain_seconds)
    server._loop = asyncio.get_running_loop()
    return server


async def test_the_first_sigterm_is_held_then_released() -> None:
    server = make_server(drain_seconds=1)

    server.handle_exit(signal.SIGTERM, None)
    held = (draining(), server.should_exit)
    await asyncio.sleep(1.2)

    assert held == (True, False)
    assert server.should_exit


async def test_a_second_sigterm_exits_at_once() -> None:
    server = make_server(drain_seconds=60)

    server.handle_exit(signal.SIGTERM, None)
    server.handle_exit(signal.SIGTERM, None)

    assert server.should_exit
    assert server._held is not None
    assert server._held.cancelled()


async def test_sigint_is_never_held() -> None:
    server = make_server(drain_seconds=60)

    server.handle_exit(signal.SIGINT, None)

    assert server.should_exit
    assert draining()


async def test_no_hold_when_the_delay_is_zero() -> None:
    server = make_server(drain_seconds=0)

    server.handle_exit(signal.SIGTERM, None)

    assert server.should_exit
    assert draining()
