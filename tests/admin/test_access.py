"""The Cloudflare Access check in front of the admin (ADR-0028 rule 4)."""

import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from recipe_app.admin.access import AccessCheck, AccessVerifier, Role, parse_roles
from recipe_app.api.headers import SecurityHeaders

pytestmark = pytest.mark.anyio

TEAM = "stovekin.cloudflareaccess.com"
AUD = "a" * 64
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PHOTOS_ID = "0" * 32 + ".access"
WRITER_ID = "1" * 32 + ".access"
ROLES = {
    "owner@example.com": Role.OWNER,
    PHOTOS_ID: Role.PHOTOS,
    WRITER_ID: Role.WRITER,
}


def token(key: Any = KEY, algorithm: str = "RS256", **changes: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": f"https://{TEAM}",
        "aud": [AUD],
        "email": "Owner@Example.com",
        "iat": now,
        "exp": now + 600,
        **changes,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=algorithm)


def app() -> Any:
    inner = FastAPI()

    @inner.get("/api/me")
    async def me(request: Request) -> dict[str, str]:
        person = request.scope["state"]["person"]
        return {"email": person.email, "role": person.role.value}

    @inner.get("/readyz")
    @inner.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    verifier = AccessVerifier(TEAM, AUD, ROLES, key_for=lambda _: KEY.public_key())
    return SecurityHeaders(AccessCheck(inner, verifier))


async def get(path: str, assertion: str | None) -> Any:
    headers = {"Cf-Access-Jwt-Assertion": assertion} if assertion else {}
    transport = ASGITransport(app=app())
    async with AsyncClient(transport=transport, base_url="http://admin") as client:
        return await client.get(path, headers=headers)


async def test_a_valid_token_from_a_known_person_passes() -> None:
    response = await get("/api/me", token())
    assert response.status_code == 200
    assert response.json() == {"email": "owner@example.com", "role": "owner"}
    assert response.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize(
    "assertion",
    [
        None,
        "not-a-jwt",
        token(key=OTHER_KEY),  # signed by someone else
        token(aud=["b" * 64]),  # another Access application
        token(iss="https://evil.cloudflareaccess.com"),
        token(exp=int(time.time()) - 120),  # expired, beyond the leeway
        token(email=None),
        # A service token names its client id instead of an email; both at
        # once, or a malformed id, is no identity.
        token(email=None, common_name="not-a-client-id"),
        token(common_name=PHOTOS_ID),
        token(key="secret-shared-key-" * 3, algorithm="HS256"),  # alg swap
    ],
    ids=[
        "missing",
        "garbage",
        "wrong-key",
        "wrong-aud",
        "wrong-iss",
        "expired",
        "no-email",
        "bad-client-id",
        "email-and-client-id",
        "hs256",
    ],
)
async def test_anything_else_is_refused_with_401(assertion: str | None) -> None:
    response = await get("/api/me", assertion)
    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["cache-control"] == "no-store"


async def test_a_valid_token_without_a_role_is_refused_with_403() -> None:
    response = await get("/api/me", token(email="someone@example.com"))
    assert response.status_code == 403


async def test_the_health_check_needs_no_token() -> None:
    assert (await get("/healthz", None)).status_code == 200
    assert (await get("/readyz", None)).status_code == 200


def test_roles_are_parsed_strictly() -> None:
    assert parse_roles('{" Owner@Example.com ": "owner"}') == {
        "owner@example.com": Role.OWNER
    }
    for raw in ("", "[]", "{}", '{"not-an-email": "owner"}', '{"a@b.c": "admin"}'):
        with pytest.raises(ValueError, match="ADMIN_ROLES") as error:
            parse_roles(raw)
        assert "a@b.c" not in str(error.value)


async def test_a_service_token_signs_in_as_its_client_id() -> None:
    response = await get("/api/me", token(email=None, common_name=PHOTOS_ID))
    assert response.status_code == 200
    assert response.json() == {"email": PHOTOS_ID, "role": "photos"}
    writer = await get("/api/me", token(email=None, common_name=WRITER_ID))
    assert writer.json()["role"] == "writer"
    unknown = await get("/api/me", token(email=None, common_name="2" * 32 + ".access"))
    assert unknown.status_code == 403


async def test_a_service_token_given_more_than_writing_is_refused() -> None:
    inner = FastAPI()

    @inner.get("/api/me")
    async def me() -> dict[str, str]:
        return {}

    # Even if a role map slipped past parse_roles.
    verifier = AccessVerifier(
        TEAM, AUD, {WRITER_ID: Role.OWNER}, key_for=lambda _: KEY.public_key()
    )
    transport = ASGITransport(app=AccessCheck(inner, verifier))
    async with AsyncClient(transport=transport, base_url="http://admin") as client:
        response = await client.get(
            "/api/me",
            headers={
                "Cf-Access-Jwt-Assertion": token(email=None, common_name=WRITER_ID)
            },
        )
    assert response.status_code == 403


def test_service_tokens_can_only_write() -> None:
    assert parse_roles(f'{{"{PHOTOS_ID}": "photos", "{WRITER_ID}": "writer"}}') == {
        PHOTOS_ID: Role.PHOTOS,
        WRITER_ID: Role.WRITER,
    }
    for raw in (
        f'{{"{WRITER_ID}": "owner"}}',
        f'{{"{WRITER_ID}": "reviewer"}}',
        '{"a@b.c": "photos"}',
    ):
        with pytest.raises(ValueError, match="ADMIN_ROLES"):
            parse_roles(raw)
