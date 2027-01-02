"""Notice a catalog publish without a restart (ADR-0028 rule 6).

The API holds the catalog in memory (search, ranking, the cached
/ingredients and /staples bodies). Recipes are read from the database on
every request, so a recipe publish needs nothing here; an ingredient publish
changes `catalog_state.content_hash`, and this module reloads the catalog
when it sees a new one.

It checks on requests, at most once per interval, with one single-row read.
It never polls in the background: an idle instance stays idle, so it doesn't
keep a scale-to-zero database awake (Neon's free plan). The first request
after a quiet spell may see the old catalog for that one request while the
check runs; every request after it sees the new one.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)

# ADR-0028 rule 6: a publish reaches users within a minute.
CHECK_EVERY_SECONDS = 15.0


class CatalogWatch:
    def __init__(
        self,
        served_hash: str,
        read_hash: Callable[[], Awaitable[str | None]],
        reload: Callable[[], Awaitable[str]],
        *,
        every: float = CHECK_EVERY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.served_hash = served_hash
        self._read_hash = read_hash
        self._reload = reload
        self._every = every
        self._clock = clock
        self._checked_at = clock()
        self._lock = asyncio.Lock()

    async def fresh(self) -> None:
        """Reload the catalog if a publish changed it since the last check."""
        if self._clock() - self._checked_at < self._every:
            return
        if self._lock.locked():
            # Another request is checking or reloading: serve what we have.
            return
        async with self._lock:
            if self._clock() - self._checked_at < self._every:
                return
            self._checked_at = self._clock()
            try:
                current = await self._read_hash()
                if current is None or current == self.served_hash:
                    return
                logger.info(
                    "catalog changed from %s to %s: reloading",
                    self.served_hash,
                    current,
                )
                self.served_hash = await self._reload()
                logger.info("now serving catalog %s", self.served_hash)
            except Exception:
                # Keep serving the catalog we have; try again next interval.
                logger.exception("catalog check failed; serving %s", self.served_hash)
