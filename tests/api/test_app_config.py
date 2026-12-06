"""GET /api/v1/app-config and its config file (stovekin-mobile ADR-0010 rule 10)."""

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from recipe_app.api.app_config import load_app_config, parse_app_config

pytestmark = pytest.mark.anyio

URL = "/api/v1/app-config"

GOOD = """
[ios]
min_build = 3
recommended_build = 4
released = [{ build = 3, date = 2027-01-10 }, { build = 4, date = 2027-02-01 }]

[android]
min_build = 0
recommended_build = 0

[flags]
plan_my_week = false
"""


def test_the_shipped_file_is_valid() -> None:
    # The CI check of rule 10: a minimum above the newest released build, or
    # any other mistake in app_config.toml, fails here and at API startup.
    config = load_app_config()
    for platform in (config.ios, config.android):
        newest = platform.released[-1].build if platform.released else 0
        assert platform.min_build <= platform.recommended_build <= newest


def test_a_consistent_file_parses() -> None:
    config = parse_app_config(GOOD)
    assert config.ios.min_build == 3
    assert config.flags == {"plan_my_week": False}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("recommended_build = 4", "recommended_build = 5"), "above the newest"),
        (("min_build = 3", "min_build = 5"), "at least min_build"),
        (("build = 3,", "build = 4,"), "unique"),
        (("plan_my_week", "Plan-My-Week"), "lower_snake_case"),
        (("[flags]", "[flags]\nsurprise = 1"), None),
        (
            ("[android]", "[android]\nstore_url = 'https://evil.example'"),
            "Extra inputs",
        ),
    ],
)
def test_inconsistent_files_are_refused(
    change: tuple[str, str], message: str | None
) -> None:
    text = GOOD.replace(*change)
    with pytest.raises(ValidationError) as error:
        parse_app_config(text)
    if message:
        assert message in str(error.value)


async def test_route_shape_and_cache(client: AsyncClient) -> None:
    response = await client.get(URL)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"ios", "android", "flags"}
    assert set(body["ios"]) == {"min_build", "recommended_build"}
    assert "store_url" not in response.text
    assert response.headers["cache-control"] == "public, max-age=300"
    etag = response.headers["etag"]

    again = await client.get(URL, headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "public, max-age=300"
