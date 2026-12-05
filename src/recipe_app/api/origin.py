"""The origin lock (ADR-0024 rule 2a): only the Cloudflare Worker may call the API.

The Worker adds `X-Origin-Auth` with a key from its secret store. A request
whose header matches none of the configured keys gets a 403 before anything
else runs: no access line, no span, no database work. That keeps a scan of
the service's own `run.app` address cheap, and keeps it out of the logs,
which are billed by volume. Refusals are counted and logged at most once a
minute per process instead.

The probes are exempt: Cloud Run calls them on the container directly, and
their answers reveal nothing. The header is removed before the request goes
on, so no later layer can log or trace the key.
"""

import hmac
import logging
import time
from collections.abc import Callable

from starlette.types import ASGIApp, Receive, Scope, Send

from recipe_app.api.guards import EXEMPT_PATHS
from recipe_app.api.headers import SecurityHeaders
from recipe_app.api.problems import forbidden

logger = logging.getLogger(__name__)

HEADER = b"x-origin-auth"
LOG_INTERVAL_SECONDS = 60.0


class RefusalLog:
    """Counts refusals and logs the count at most once per interval.

    The first refusal is logged at once, so a misconfigured Worker shows up
    within seconds of a deploy; later ones are summed into the next line.
    """

    def __init__(
        self,
        interval: float = LOG_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.interval = interval
        self.clock = clock
        self.pending = 0
        self.last: float | None = None

    def note(self) -> None:
        self.pending += 1
        now = self.clock()
        if self.last is not None and now - self.last < self.interval:
            return
        logger.warning(
            "refused %d request(s) without a valid origin key since the last report",
            self.pending,
        )
        self.pending = 0
        self.last = now


class OriginLock:
    """Lets through only requests that carry one of `keys` in `X-Origin-Auth`.

    Every key is compared, in constant time, whatever the earlier results,
    so the answer's timing says nothing about which key came close.
    """

    def __init__(
        self,
        app: ASGIApp,
        keys: tuple[bytes, ...],
        refusals: RefusalLog | None = None,
    ) -> None:
        if not keys:
            raise ValueError("the origin lock needs at least one key")
        self.app = app
        self.keys = keys
        self.refusals = refusals or RefusalLog()
        self.refuse = SecurityHeaders(forbidden())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = scope["headers"]
        if scope["path"] in EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return
        sent = [value for name, value in headers if name == HEADER]
        if len(sent) != 1 or not self._matches(sent[0]):
            self.refusals.note()
            await self.refuse(scope, receive, send)
            return
        inner = dict(scope)
        inner["headers"] = [(name, value) for name, value in headers if name != HEADER]
        await self.app(inner, receive, send)

    def _matches(self, sent: bytes) -> bool:
        matched = False
        for key in self.keys:
            matched |= hmac.compare_digest(sent, key)
        return matched
