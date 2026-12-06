"""GET /api/v1/labels and its file (ADR-0025)."""

from importlib.resources import files

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from recipe_app.api.labels import load_labels, parse_labels
from recipe_app.domain.tags import Cuisine, Mood

pytestmark = pytest.mark.anyio

URL = "/api/v1/labels"
SHIPPED = files("recipe_app.api").joinpath("labels.toml").read_text("utf-8")


def test_the_shipped_file_labels_every_tag_in_order() -> None:
    labels = load_labels()
    assert [c.id for c in labels.cuisines][:2] == ["north-indian", "south-indian"]
    assert {c.id for c in labels.cuisines} == {c.value for c in Cuisine}
    assert {m.id for m in labels.moods} == {m.value for m in Mood}
    assert [t.id for t in labels.times] == ["any", "15", "30", "60", "over-60"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # A cuisine the recipes use, with no label.
        (('[[cuisines]]\nid = "thai"\nlabel = "Thai"\n\n', ""), "no label for thai"),
        # A label for a tag that doesn't exist.
        (
            (
                '[[cuisines]]\nid = "thai"',
                '[[cuisines]]\nid = "x-y"\nlabel = "X"\n\n[[cuisines]]\nid = "thai"',
            ),
            "x-y is not a known id",
        ),
        (('label = "Thai"', 'label = "<b>Thai</b>"'), "pattern"),
        (('label = "Thai"', 'label = ""'), "pattern"),
        (('id = "any"', 'id = "egg"'), "listed twice"),
        (('id = "nuts"', 'id = "nut"'), "free_from: no label for nuts"),
        (('id = "over-60"', 'id = "60-plus"'), "times: no label for over-60"),
        (('label = "Thai"', 'label = " Thai"'), "pattern"),
        (('[[moods]]\nid = "spicy"', '[[moods]]\nid = "spicy"\nemoji = "x"'), "Extra"),
    ],
)
def test_bad_files_are_refused(change: tuple[str, str], message: str) -> None:
    assert change[0] in SHIPPED
    with pytest.raises(ValidationError) as error:
        parse_labels(SHIPPED.replace(*change, 1))
    assert message in str(error.value)


async def test_route_shape_and_cache(client: AsyncClient) -> None:
    response = await client.get(URL)
    assert response.status_code == 200
    body = response.json()
    assert list(body) == [
        "diets",
        "times",
        "courses",
        "moods",
        "weather",
        "cuisines",
        "allergens",
        "free_from",
    ]
    assert body["weather"][0] == {
        "id": "cool-down",
        "label": "Need to cool down",
        "pick": "Cooling pick",
    }
    assert set(body["diets"][0]) == {"id", "label", "short", "hint"}
    assert response.headers["cache-control"] == "public, max-age=300"
    etag = response.headers["etag"]

    again = await client.get(URL, headers={"If-None-Match": etag})
    assert again.status_code == 304
