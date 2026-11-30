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
        self._held: asyncio.TimerHandle | None = None

    async def serve(self, sockets: list[socket.socket] | None = None) -> None:
        self._loop = asyncio.get_running_loop()
        await super().serve(sockets)

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        loop = self._loop_to_hold_on(sig)
        if loop is not None:
            begin_draining()
            logger.info(
                "SIGTERM: not ready; still serving for %ds before the drain",
                self.drain_seconds,
            )
            # A signal handler runs on the loop's own thread, between two
            # steps of the loop, so scheduling from here is safe. uvicorn
            # checks should_exit every 0.1 s, so nothing needs waking.
            self._held = loop.call_later(self.drain_seconds, self._release, sig, frame)
            return
        # A second SIGTERM, or SIGINT (Ctrl+C), means now.
        if self._held is not None:
            self._held.cancel()
        begin_draining()
        super().handle_exit(sig, frame)

    def _loop_to_hold_on(self, sig: int) -> asyncio.AbstractEventLoop | None:
        """The loop to schedule the release on, if this signal is held: only
        the first SIGTERM, with a delay, while the server is running."""
        first_sigterm = (
            sig == signal.SIGTERM
            and self.drain_seconds > 0
            and self._held is None
            and not self.should_exit
        )
        return self._loop if first_sigterm else None

    def _release(self, sig: int, frame: FrameType | None) -> None:
        logger.info("draining in-flight requests")
        super().handle_exit(sig, frame)
