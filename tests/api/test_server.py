"""The readiness hold in front of uvicorn's drain (ADR-0014 rule 2).

The subprocess tests in tests/chaos/test_shutdown.py prove it end to end;
these pin each branch of handle_exit without a real server.
"""

import asyncio
import signal

import pytest
import uvicorn

from recipe_app.api.readiness import draining
from recipe_app.api.server import DrainingServer

pytestmark = pytest.mark.anyio


def make_server(drain_seconds: int, *, started: bool = True) -> DrainingServer:
    server = DrainingServer(uvicorn.Config("tests:nothing"), drain_seconds)
    server._loop = asyncio.get_running_loop()
    server.started = started
    return server


async def test_the_first_sigterm_is_held_then_released() -> None:
    server = make_server(drain_seconds=1)

    server.handle_exit(signal.SIGTERM, None)
    held = (draining(), server.should_exit)
    await asyncio.sleep(0.5)
    still_held = server.should_exit
    await asyncio.sleep(0.8)

    assert held == (True, False)
    assert not still_held
    assert server.should_exit
    # uvicorn re-raises it after the drain, so the process ends by SIGTERM.
    assert server._captured_signals == [signal.SIGTERM]


async def test_a_second_sigterm_exits_at_once_and_the_release_does_nothing() -> None:
    server = make_server(drain_seconds=1)

    server.handle_exit(signal.SIGTERM, None)
    await asyncio.sleep(0.1)
    server.handle_exit(signal.SIGTERM, None)
    now = server.should_exit
    await asyncio.sleep(1.2)

    assert now
    assert server._captured_signals == [signal.SIGTERM]


async def test_sigint_is_never_held() -> None:
    server = make_server(drain_seconds=60)

    server.handle_exit(signal.SIGINT, None)

    assert server.should_exit
    assert draining()


async def test_no_hold_when_the_delay_is_zero() -> None:
    server = make_server(drain_seconds=0)

    server.handle_exit(signal.SIGTERM, None)

    assert server.should_exit


async def test_no_hold_during_startup() -> None:
    """The port isn't open yet, so nothing is routed here to wait for."""
    server = make_server(drain_seconds=60, started=False)

    server.handle_exit(signal.SIGTERM, None)

    assert server.should_exit
