"""uvicorn's server, holding the first SIGTERM before it drains (ADR-0014 rule 2).

Kubernetes sends SIGTERM and takes the pod out of its Service's endpoints at
about the same time, and every node's load balancing takes a moment more to
catch up. A pod that closed its port at once would fail the requests still
on their way. So the first SIGTERM starts a delay in which every request is
still served and /readyz answers 503; only then does uvicorn get the signal
and run its bounded drain (ADR-0013 rule 7).

uvicorn installs its own signal handlers when it starts serving, so the hold
overrides `Server.handle_exit` rather than installing a handler of its own.
"""

import asyncio
import logging
import signal
import socket
from types import FrameType

import uvicorn

from recipe_app.api.readiness import begin_draining

logger = logging.getLogger(__name__)


class DrainingServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, drain_seconds: int) -> None:
        super().__init__(config)
        self.drain_seconds = drain_seconds
        self._loop: asyncio.AbstractEventLoop | None = None
        self._holding = False

    async def serve(self, sockets: list[socket.socket] | None = None) -> None:
        self._loop = asyncio.get_running_loop()
        await super().serve(sockets)

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        """Runs as a signal handler: it may interrupt the event loop between
        any two bytecodes, so it only sets plain attributes and hands the
        rest to the loop by call_soon_threadsafe, the documented safe route.
        """
        loop = self._loop
        if loop is not None and self._holds(sig):
            self._holding = True
            begin_draining()
            loop.call_soon_threadsafe(self._hold, sig, frame)
            return
        # A second SIGTERM, SIGINT (Ctrl+C), or any signal during startup
        # means now. A pending release then finds should_exit set and does
        # nothing.
        begin_draining()
        super().handle_exit(sig, frame)

    def _holds(self, sig: int) -> bool:
        """Only the first SIGTERM, with a delay, once the server is serving.
        During startup the port is still closed, so nothing is routed here
        and holding would buy nothing."""
        return (
            sig == signal.SIGTERM
            and self.drain_seconds > 0
            and self.started
            and not self._holding
            and not self.should_exit
        )

    def _hold(self, sig: int, frame: FrameType | None) -> None:
        if self.should_exit or self._loop is None:
            return
        logger.info(
            "SIGTERM: not ready; still serving for %ds before the drain",
            self.drain_seconds,
        )
        self._loop.call_later(self.drain_seconds, self._release, sig, frame)

    def _release(self, sig: int, frame: FrameType | None) -> None:
        if self.should_exit:
            return
        logger.info("draining in-flight requests")
        super().handle_exit(sig, frame)
