"""Who is asking: the Cloudflare Access check (ADR-0028 rule 4).

Cloudflare Access signs every request it lets through with a JWT in the
`Cf-Access-Jwt-Assertion` header. The admin checks it on every request,
fail-closed: signature against the team's published keys (RS256 only),
issuer, audience, expiry. A request that reached Cloud Run some other way has
no valid token and gets 401. A valid token whose email has no admin role
gets 403. Nothing here handles a password.

Scripts sign in with an Access service token instead (rule 4): its JWT names
the token's client id in `common_name` and has no email. A service token can
only be a writer, or `photos`, which may change nothing but a recipe's
`image` (rule 8; enforced on content in admin.editing).
"""

import json
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import anyio
import jwt
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

HEADER = b"cf-access-jwt-assertion"
# Clock skew allowed between Cloudflare and Cloud Run.
LEEWAY_SECONDS = 30


class Role(StrEnum):
    """Phase 2 is read only, so every role can only read (ADR-0028 rule 4)."""

    OWNER = "owner"
    PUBLISHER = "publisher"
    REVIEWER = "reviewer"
    WRITER = "writer"
    READER = "reader"
    # scripts/photos.py's service token: drafts that change only `image`.
    PHOTOS = "photos"


# The roles a service token may hold: automated writers are writers only.
SERVICE_ROLES = frozenset({Role.WRITER, Role.PHOTOS})
# A service token's client id, as Access puts it in `common_name`.
SERVICE_ID = re.compile(r"[0-9a-f]{32}\.access")


@dataclass(frozen=True, slots=True)
class Person:
    email: str
    role: Role


class AccessDeniedError(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


KeyLookup = Callable[[str], Any]


@dataclass(frozen=True, slots=True)
class AccessVerifier:
    """Checks one Access token. `key_for` maps a token to its signing key."""

    team_domain: str  # e.g. stovekin.cloudflareaccess.com
    audience: str  # the Access application's AUD tag
    roles: Mapping[str, Role]  # lower-cased email -> role
    key_for: KeyLookup

    @property
    def issuer(self) -> str:
        return f"https://{self.team_domain}"

    def verify(self, token: str) -> Person:
        try:
            key = self.key_for(token)
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "iss", "aud"]},
            )
        except (jwt.PyJWTError, ValueError) as error:
            reason = f"invalid access token: {type(error).__name__}"
            raise AccessDeniedError(401, reason) from None
        identity = _identity(claims)
        if identity is None:
            raise AccessDeniedError(401, "invalid access token: no identity")
        role = self.roles.get(identity)
        if role is None:
            raise AccessDeniedError(403, "no admin role for this account")
        if SERVICE_ID.fullmatch(identity) and role not in SERVICE_ROLES:
            raise AccessDeniedError(403, "a service token can only write")
        return Person(identity, role)


def _identity(claims: Mapping[str, Any]) -> str | None:
    """A person's email, or a service token's client id; never both."""
    email = claims.get("email")
    service = claims.get("common_name")
    if isinstance(email, str) and email.strip() and not service:
        return email.strip().lower()
    if isinstance(service, str) and SERVICE_ID.fullmatch(service) and not email:
        return service
    return None


def team_keys(team_domain: str) -> KeyLookup:
    """Cloudflare's published signing keys for the team, cached for an hour."""
    client = jwt.PyJWKClient(
        f"https://{team_domain}/cdn-cgi/access/certs",
        cache_keys=True,
        lifespan=3600,
        timeout=5,
    )

    def key_for(token: str) -> Any:
        return client.get_signing_key_from_jwt(token).key

    return key_for


def parse_roles(raw: str) -> dict[str, Role]:
    """ADMIN_ROLES: a JSON object of email (or service token client id) ->
    role. Errors never echo emails."""
    try:
        data = json.loads(raw)
    except ValueError:
        raise ValueError("ADMIN_ROLES must be a JSON object") from None
    if not isinstance(data, dict) or not data:
        raise ValueError("ADMIN_ROLES must be a non-empty JSON object")
    roles: dict[str, Role] = {}
    for key, role in data.items():
        service = isinstance(key, str) and SERVICE_ID.fullmatch(key) is not None
        if not isinstance(key, str) or not (service or "@" in key):
            raise ValueError(
                "ADMIN_ROLES has a key that is not an email address "
                "or a service token client id"
            )
        try:
            found = Role(role)
        except ValueError:
            known = ", ".join(r.value for r in Role)
            raise ValueError(
                f"ADMIN_ROLES has an unknown role; use one of {known}"
            ) from None
        if service and found not in SERVICE_ROLES:
            raise ValueError("ADMIN_ROLES gives a service token more than writing")
        if not service and found is Role.PHOTOS:
            raise ValueError("ADMIN_ROLES: the photos role is for a service token")
        roles[key if service else key.strip().lower()] = found
    return roles


class AccessCheck:
    """ASGI middleware: every HTTP request needs a valid token, except the probes
    (/healthz and /readyz).

    The person is put in `scope["state"]["person"]` for the routes. The key
    lookup may fetch Cloudflare's keys over the network, so it runs in a
    worker thread.
    """

    # /readyz too: Cloud Run's front end reserves /healthz on public URLs, so
    # a check from outside the container uses /readyz (as the API's does).
    OPEN_PATHS = frozenset({"/healthz", "/readyz"})

    def __init__(self, app: ASGIApp, verifier: AccessVerifier) -> None:
        self.app = app
        self.verifier = verifier
        self._refused = 0
        self._reported = time.monotonic()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self.OPEN_PATHS:
            await self.app(scope, receive, send)
            return
        token = dict(scope["headers"]).get(HEADER, b"").decode("latin-1")
        try:
            if not token:
                raise AccessDeniedError(401, "no access token")
            person = await anyio.to_thread.run_sync(self.verifier.verify, token)
        except AccessDeniedError as denied:
            self._note_refusal(denied)
            await _problem(send, denied.status)
            return
        scope.setdefault("state", {})["person"] = person
        await self.app(scope, receive, send)

    def _note_refusal(self, denied: AccessDeniedError) -> None:
        # One line a minute at most, so a scan can't flood the logs.
        self._refused += 1
        now = time.monotonic()
        if now - self._reported >= 60:
            logger.warning(
                "refused %d admin request(s) since the last report; latest: %s",
                self._refused,
                denied.reason,
            )
            self._refused, self._reported = 0, now


async def _problem(send: Send, status: int) -> None:
    title = "Sign in through Cloudflare Access" if status == 401 else "Not allowed"
    body = json.dumps({"type": "about:blank", "title": title, "status": status})
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/problem+json"),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body.encode()})
