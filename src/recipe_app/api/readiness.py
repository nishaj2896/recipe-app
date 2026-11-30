"""Is this process taking new requests? (ADR-0014 rules 1 and 2).

Only one thing makes it say no: SIGTERM has arrived. A signal reaches the
whole process, so the flag belongs to the process, not to one app. There is
no "starting" answer, because uvicorn opens its port only after the lifespan
has loaded the catalog: until then a probe's connection is refused. And it
never asks the database, so a database outage can't pull every pod out of
the load balancer at once.
"""


class _Drain:
    """Set from a signal handler, so it is a plain attribute, nothing more."""

    draining = False


_DRAIN = _Drain()


def begin_draining() -> None:
    _DRAIN.draining = True


def stop_draining() -> None:
    """Tests only: tests share one process, so one flag."""
    _DRAIN.draining = False


def draining() -> bool:
    return _DRAIN.draining
