"""Is the publisher's code the code the API serves? (ADR-0028 rule 4)

The publisher checks a changeset with its own loader and food-rule code, and
the API then serves the rows it wrote. Both must be the same build, or a
publish could be checked by one version of the rules and served by another.
So before it publishes, the publisher asks Cloud Run which revision serves
all of the API's traffic and which image that revision runs, and refuses:

- while a deploy is rolling out (a newer revision exists than the one
  serving, as when a candidate waits at 0 % or a rollback left one behind);
- when traffic is split, or no revision serves all of it;
- when the serving image is not the publisher's own image (the deploy sets
  both to the same digest).

Cloud Run's Admin API is read with the job's own service account through
the metadata server, so no key is stored and no library is added to the
image.
"""

import json
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

RUN_API = "https://run.googleapis.com/v2/"
METADATA_URL = (  # the job's access token, from the metadata server
    "http://metadata.google.internal/computeMetadata/v1/"
    "instance/service-accounts/default/token"
)
LATEST = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
TIMEOUT_SECONDS = 10

Fetch = Callable[[str], Mapping[str, Any]]


class NotServingError(Exception):
    """The publisher's code is not the code serving users: don't publish."""


def check_serving(fetch: Fetch, service: str, own_image: str) -> str:
    """Return the serving revision's name, or raise NotServingError.

    `service` is the full name, projects/<p>/locations/<r>/services/<s>.
    """
    found = fetch(RUN_API + service)
    statuses = found.get("trafficStatuses") or []
    full = [s for s in statuses if s.get("percent") == 100]
    if len(full) != 1:
        raise NotServingError("no single revision serves all of the API's traffic")
    target = full[0]
    serving = (
        _short(found.get("latestReadyRevision", ""))
        if target.get("type") == LATEST
        else target.get("revision", "")
    )
    if not serving:
        raise NotServingError("the API's serving revision is unknown")
    if _short(found.get("latestCreatedRevision", "")) != serving:
        raise NotServingError("a deploy of the API is rolling out")
    revision = fetch(f"{RUN_API}{service}/revisions/{serving}")
    images = [c.get("image") for c in revision.get("containers") or []]
    if images != [own_image]:
        raise NotServingError(
            f"the API's revision {serving} runs another build than the publisher"
        )
    return serving


def metadata_fetch(url: str) -> Mapping[str, Any]:
    """GET a Cloud Run Admin API URL as this service account."""
    return _call("GET", url)


def start_job(job: str) -> None:
    """Start a Cloud Run job execution (the admin starts the publisher).

    `job` is the full name, projects/<p>/locations/<r>/jobs/<j>. The admin's
    service account may run the job but not override its arguments.
    """
    _call("POST", f"{RUN_API}{job}:run", b"{}")


def _call(method: str, url: str, body: bytes | None = None) -> Mapping[str, Any]:
    if not url.startswith(RUN_API):
        raise ValueError("only the Cloud Run Admin API is read")
    token_request = urllib.request.Request(
        METADATA_URL, headers={"Metadata-Flavor": "Google"}
    )
    # Both URLs are fixed: the metadata server and the Cloud Run Admin API.
    with urllib.request.urlopen(token_request, timeout=TIMEOUT_SECONDS) as answer:  # noqa: S310
        token = json.load(answer)["access_token"]
    request = urllib.request.Request(  # noqa: S310
        url,
        data=body,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:  # noqa: S310
        found: Mapping[str, Any] = json.load(answer)
    return found


def _short(name: str) -> str:
    return name.rsplit("/", 1)[-1]
