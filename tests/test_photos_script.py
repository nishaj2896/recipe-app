"""scripts/photos.py: publishing dish photos to R2 (ADR-0021 rules 2, 3, 8 and 11)."""

import dataclasses
import hashlib
import importlib.util
import io
import json
import shutil
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID

import pytest
from PIL import Image

from recipe_app.infra.canonical_toml import format_catalog_file, format_recipes_dir
from recipe_app.infra.data import load_catalog, load_recipe_book

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "photos.py"
DATA = ROOT / "data"
JOLLOF = "01a18c4a-5f8e-7c60-acaf-8a4fe25a35f2"  # has a photo
BOBOTIE = "01a18c4a-5f93-7445-b9e5-2ace755af2f9"
AFRICAN = "african-and-caribbean.toml"


@pytest.fixture(scope="module")
def photos() -> ModuleType:
    spec = importlib.util.spec_from_file_location("photos", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def by_slug(photos: ModuleType) -> Any:
    return photos.dishes(DATA)


def picture(path: Path, size: tuple[int, int], dish_at: int) -> bytes:
    """A grey table with a red dish centred at x = dish_at."""
    image = Image.new("RGB", size, (200, 200, 200))
    height = size[1]
    for x in range(max(0, dish_at - height // 4), min(size[0], dish_at + height // 4)):
        for y in range(height // 4, 3 * height // 4):
            image.putpixel((x, y), (220, 40, 30))
    out = io.BytesIO()
    image.save(out, "PNG")
    path.write_bytes(out.getvalue())
    return out.getvalue()


# --- names ----------------------------------------------------------------


def test_the_slug_is_the_prompts_save_as_name(photos: ModuleType) -> None:
    assert photos.slug("Momos (Chicken)") == "momos-chicken"
    assert photos.slug("Crème Brûlée") == "creme-brulee"


def test_a_redo_matches_its_recipe(photos: ModuleType, by_slug: Any) -> None:
    assert photos.match("jollof-rice", by_slug).name == "Jollof Rice"
    assert photos.match("jollof-rice-2", by_slug).name == "Jollof Rice"
    assert photos.match("not-a-dish", by_slug) is None


# --- crop -----------------------------------------------------------------


def test_the_crop_follows_the_dish(photos: ModuleType, tmp_path: Path) -> None:
    picture(tmp_path / "a.png", (1408, 768), dish_at=300)
    with Image.open(tmp_path / "a.png") as image:
        x0, y0, x1, y1 = photos.crop_box(image)

    assert (y0, y1, x1 - x0) == (0, 768, 768)
    assert x0 == 0  # the dish is left of centre; the crop stops at the edge


def test_the_crop_never_reaches_the_watermark(
    photos: ModuleType, tmp_path: Path
) -> None:
    """A dish far right still leaves the bottom-right sparkle out (x 1264+)."""
    picture(tmp_path / "a.png", (1408, 768), dish_at=1300)
    with Image.open(tmp_path / "a.png") as image:
        x0, _, x1, _ = photos.crop_box(image)
        by_hand = photos.crop_box(image, x0=900)

    assert x0 == 484
    assert x1 <= 1264
    assert by_hand[0] == 484


def test_a_tall_picture_is_cropped_in_the_middle(
    photos: ModuleType, tmp_path: Path
) -> None:
    picture(tmp_path / "a.png", (600, 1000), dish_at=300)
    with Image.open(tmp_path / "a.png") as image:
        assert photos.crop_box(image) == (0, 200, 600, 800)


# --- build ----------------------------------------------------------------


def test_build_sizes_versions_and_lists_each_photo(
    photos: ModuleType, by_slug: Any, tmp_path: Path
) -> None:
    source, out = tmp_path / "set", tmp_path / "out"
    source.mkdir()
    raw = picture(source / "jollof-rice-2.png", (1408, 768), dish_at=704)
    picture(source / "bobotie.png", (2400, 1300), dish_at=1200)
    (source / "notes.txt").write_text("not a picture")
    picture(source / "not-a-dish.png", (100, 100), dish_at=50)

    # Treat bobotie as a dish with no photo yet, whatever data/ holds today.
    no_photo = dataclasses.replace(by_slug["bobotie"], alt=None)
    entries = photos.build(source, out, {**by_slug, "bobotie": no_photo})

    jollof, bobotie = sorted(entries, key=lambda e: e.name, reverse=True)
    assert jollof.recipe_id == JOLLOF
    assert jollof.version == hashlib.sha256(raw).hexdigest()[:12]
    assert jollof.sizes == [400, 800]  # 768 px tall: no 1200
    assert jollof.alt.startswith("Jollof rice")  # kept from the current photo
    assert bobotie.sizes == [400, 800, 1200]
    assert bobotie.alt == ""  # to write before apply
    folder = out / "dishes" / JOLLOF / jollof.version
    assert (folder / "original.png").read_bytes() == raw
    for width in (400, 800):
        data = (folder / f"{width}.webp").read_bytes()
        assert len(data) <= photos.BUDGETS[width]
        with Image.open(io.BytesIO(data)) as image:
            assert (image.format, image.size) == ("WEBP", (width, width))
    assert [row["name"] for row in json.loads((out / "manifest.json").read_text())]


def test_a_hand_crop_applies_to_a_dish_named_with_a_number(
    photos: ModuleType, by_slug: Any, tmp_path: Path
) -> None:
    """chicken-65 is the dish's name, not a redo of "chicken"."""
    source = tmp_path / "set"
    source.mkdir()
    picture(source / "chicken-65.png", (1408, 768), dish_at=704)

    (entry,) = photos.build(source, tmp_path / "out", by_slug, {"chicken-65": 100})

    assert entry.name == "Chicken 65"
    assert entry.notes == ["crop x0=100 of 1408x768"]


def test_a_hand_crop_for_no_picture_stops_the_build(
    photos: ModuleType, by_slug: Any, tmp_path: Path
) -> None:
    source = tmp_path / "set"
    source.mkdir()
    picture(source / "jollof-rice.png", (300, 200), dish_at=150)

    with pytest.raises(photos.PhotoError, match="chiken-65"):
        photos.build(source, tmp_path / "out", by_slug, {"chiken-65": 100})


def test_two_pictures_of_one_dish_stop_the_build(
    photos: ModuleType, by_slug: Any, tmp_path: Path
) -> None:
    source = tmp_path / "set"
    source.mkdir()
    picture(source / "jollof-rice.png", (300, 200), dish_at=150)
    picture(source / "jollof-rice-2.png", (300, 200), dish_at=150)

    with pytest.raises(photos.PhotoError, match="both Jollof Rice"):
        photos.build(source, tmp_path / "out", by_slug)


# --- upload ---------------------------------------------------------------


class FakeBucket:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put_new(self, key: str, body: bytes, content_type: str) -> bool:
        if key in self.objects:
            return False
        self.objects[key] = (body, content_type)
        return True

    def read(self, key: str) -> bytes:
        return self.objects[key][0]


@pytest.fixture
def built(photos: ModuleType, by_slug: Any, tmp_path: Path) -> Path:
    source, out = tmp_path / "set", tmp_path / "out"
    source.mkdir()
    picture(source / "bobotie.png", (1408, 768), dish_at=704)
    photos.build(source, out, by_slug)
    return out


def served(buckets: dict[str, FakeBucket], photos: ModuleType) -> Any:
    def fetch(url: str) -> tuple[int, dict[str, str], bytes]:
        key = url.removeprefix(f"{photos.MEDIA_URL}/")
        found = buckets[photos.PHOTOS_BUCKET].objects.get(key)
        if found is None:
            return 404, {}, b""
        return (
            200,
            {"Content-Type": found[1], "Cache-Control": photos.CACHE_CONTROL},
            found[0],
        )

    return fetch


def test_upload_puts_originals_privately_and_sizes_publicly(
    photos: ModuleType, built: Path
) -> None:
    buckets = {
        photos.PHOTOS_BUCKET: FakeBucket(),
        photos.ORIGINALS_BUCKET: FakeBucket(),
    }

    assert photos.upload(built, buckets, served(buckets, photos)) == (3, 0)

    (entry,) = photos.read_manifest(built)
    folder = f"dishes/{BOBOTIE}/{entry.version}"
    assert set(buckets[photos.PHOTOS_BUCKET].objects) == {
        f"{folder}/400.webp",
        f"{folder}/800.webp",
    }
    assert buckets[photos.ORIGINALS_BUCKET].objects[f"{folder}/original.png"][1] == (
        "image/png"
    )


def test_upload_again_skips_what_is_there(photos: ModuleType, built: Path) -> None:
    buckets = {
        photos.PHOTOS_BUCKET: FakeBucket(),
        photos.ORIGINALS_BUCKET: FakeBucket(),
    }
    photos.upload(built, buckets, served(buckets, photos))

    assert photos.upload(built, buckets, served(buckets, photos)) == (0, 3)


def test_upload_never_overwrites_a_different_file(
    photos: ModuleType, built: Path
) -> None:
    """ADR-0021 rule 2: a name, once written, always means the same bytes."""
    buckets = {
        photos.PHOTOS_BUCKET: FakeBucket(),
        photos.ORIGINALS_BUCKET: FakeBucket(),
    }
    (entry,) = photos.read_manifest(built)
    key = f"dishes/{BOBOTIE}/{entry.version}/400.webp"
    buckets[photos.PHOTOS_BUCKET].objects[key] = (b"other", "image/webp")

    with pytest.raises(photos.PhotoError, match="different file"):
        photos.upload(built, buckets, served(buckets, photos))

    assert buckets[photos.PHOTOS_BUCKET].objects[key] == (b"other", "image/webp")


def test_upload_stops_when_the_photo_host_serves_it_wrong(
    photos: ModuleType, built: Path
) -> None:
    buckets = {
        photos.PHOTOS_BUCKET: FakeBucket(),
        photos.ORIGINALS_BUCKET: FakeBucket(),
    }

    def no_cache_header(url: str) -> tuple[int, dict[str, str], bytes]:
        status, headers, body = served(buckets, photos)(url)
        return status, {"Content-Type": headers["Content-Type"]}, body

    with pytest.raises(photos.PhotoError, match="cache-control"):
        photos.upload(built, buckets, no_cache_header)


def test_a_dry_run_uploads_nothing(
    photos: ModuleType, built: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert photos.upload(built, {}, lambda url: pytest.fail(url), dry_run=True) == (
        0,
        0,
    )
    assert capsys.readouterr().out.count("would put") == 3


# --- apply ----------------------------------------------------------------


@pytest.fixture
def recipes_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "data" / "recipes"
    shutil.copytree(DATA / "recipes", folder)
    for name in ("ingredients.v1.toml", "nutrients.v1.toml", "unit-weights.v1.toml"):
        shutil.copy(DATA / name, tmp_path / "data")
    return folder


def test_apply_writes_the_image_lines(
    photos: ModuleType, recipes_dir: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    photos.write_manifest(
        out,
        [
            photos.Entry(
                JOLLOF, "Jollof Rice", "x", "0123456789ab", [400, 800], 'A "red" rice'
            ),
            photos.Entry(
                BOBOTIE, "Bobotie", "x", "abcdef012345", [400, 800, 1200], "Bobotie"
            ),
        ],
    )

    assert photos.apply(out, recipes_dir) == 2

    raw = (recipes_dir / AFRICAN).read_text()
    rows = {row["id"]: row for row in tomllib.loads(raw)["recipe"]}
    assert rows[JOLLOF]["image"] == {
        "version": "0123456789ab",
        "sizes": [400, 800],
        "alt": 'A "red" rice',
    }
    assert rows[BOBOTIE]["image"]["sizes"] == [400, 800, 1200]
    # The files stay in canonical form (ADR-0028 phase 0), new lines included.
    canonical = format_recipes_dir(recipes_dir)
    assert canonical[AFRICAN] == raw
    # The loader accepts every file as written.
    book = load_recipe_book(load_catalog(tmp_path / "data"), tmp_path / "data")
    image = book.content[UUID(BOBOTIE)].image
    assert image is not None
    assert image.version == "abcdef012345"


def test_apply_needs_alt_text(
    photos: ModuleType, recipes_dir: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    photos.write_manifest(
        out, [photos.Entry(BOBOTIE, "Bobotie", "x", "abcdef012345", [400, 800], " ")]
    )

    with pytest.raises(photos.PhotoError, match=r"alt.*Bobotie"):
        photos.apply(out, recipes_dir)


def test_r2_writes_are_conditional_and_cached_for_a_year(photos: ModuleType) -> None:
    """ADR-0021 rule 2: If-None-Match: * on every put; 412 means the name is taken."""
    import boto3
    from botocore.stub import Stubber

    client = boto3.client(
        "s3",
        endpoint_url="https://example.r2.cloudflarestorage.com",
        aws_access_key_id="id",
        aws_secret_access_key="secret",  # noqa: S106  a stub, never sent
        region_name="auto",
    )
    bucket = photos.R2Bucket(client, photos.PHOTOS_BUCKET)
    expected = {
        "Bucket": photos.PHOTOS_BUCKET,
        "Key": "dishes/x/0123456789ab/400.webp",
        "Body": b"webp",
        "ContentType": "image/webp",
        "CacheControl": "public, max-age=31536000, immutable",
        "IfNoneMatch": "*",
    }
    with Stubber(client) as stub:
        stub.add_response("put_object", {}, expected)
        stub.add_client_error(
            "put_object",
            service_error_code="PreconditionFailed",
            http_status_code=412,
            expected_params=expected,
        )

        assert bucket.put_new(expected["Key"], b"webp", "image/webp") is True
        assert bucket.put_new(expected["Key"], b"webp", "image/webp") is False
        stub.assert_no_pending_responses()


def test_r2_sends_checksums_only_when_required(
    photos: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cloudflare's boto3 settings: no default CRC checksums on R2 puts."""
    monkeypatch.setattr(photos, "keychain", lambda service: "test")

    buckets = photos.r2_buckets("0" * 32)

    config = buckets[photos.PHOTOS_BUCKET]._client.meta.config
    assert config.request_checksum_calculation == "when_required"
    assert config.response_checksum_validation == "when_required"


def test_an_unreachable_host_is_an_error_not_a_traceback(
    photos: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise photos.urllib.error.URLError("name not resolved")

    monkeypatch.setattr(photos.urllib.request, "urlopen", refuse)

    with pytest.raises(photos.PhotoError, match="name not resolved"):
        photos.http_fetch("https://images.example.test/x.webp")


# --- check ----------------------------------------------------------------


def test_check_lists_every_size_of_every_photo(photos: ModuleType) -> None:
    urls = photos.published("https://img.example.test", DATA)

    folder = next(u for u in urls if f"/dishes/{JOLLOF}/" in u).rsplit("/", 1)[0]
    assert [u for u in urls if u.startswith(f"{folder}/")] == [
        f"{folder}/400.webp",
        f"{folder}/800.webp",
    ]
    assert len(urls) == len(set(urls))


def test_check_names_each_photo_served_wrong(photos: ModuleType) -> None:
    good = {"Content-Type": "image/webp", "Cache-Control": photos.CACHE_CONTROL}
    answers = {
        "https://h/a.webp": (200, good, b""),
        "https://h/b.webp": (404, {}, b""),
        "https://h/c.webp": (200, {**good, "Content-Type": "text/html"}, b""),
        "https://h/d.webp": (200, {**good, "Cache-Control": "max-age=60"}, b""),
    }
    pauses = []

    problems = photos.check(
        list(answers), answers.__getitem__, lambda: pauses.append(1)
    )

    assert problems == [
        "https://h/b.webp: status 404",
        "https://h/c.webp: content-type 'text/html'",
        "https://h/d.webp: cache-control 'max-age=60'",
    ]
    assert len(pauses) == 4  # spaced out under the rate limit


def test_check_retries_a_network_error_once(photos: ModuleType) -> None:
    good = (200, {"Content-Type": "image/webp", "Cache-Control": "immutable"}, b"")
    calls: dict[str, int] = {}

    def head(url: str) -> Any:
        calls[url] = calls.get(url, 0) + 1
        if url == "https://h/blip.webp" and calls[url] == 1:
            raise photos.PhotoError(f"{url}: timed out")
        if url == "https://h/down.webp":
            raise photos.PhotoError(f"{url}: name not resolved")
        return good

    problems = photos.check(
        ["https://h/blip.webp", "https://h/down.webp"], head, lambda: None
    )

    assert problems == ["https://h/down.webp: name not resolved"]
    assert calls == {"https://h/blip.webp": 2, "https://h/down.webp": 2}


# --- ingredient photos (ADR-0021 rule 13) ------------------------------------


def square_picture(path: Path, side: int = 1024) -> None:
    """Slate with a white sparkle where the image tool puts it."""
    image = Image.new("RGB", (side, side), (40, 40, 40))
    mark = round(0.88 * side)
    image.paste((255, 255, 255), (mark - 20, mark - 20, mark + 20, mark + 20))
    image.save(path)


def test_ingredient_pictures_match_by_id_and_leave_out_the_mark(
    photos: ModuleType, tmp_path: Path
) -> None:
    source = tmp_path / "in"
    source.mkdir()
    square_picture(source / "paneer.png")
    square_picture(source / "nothing-like-this.png")
    out = tmp_path / "out"

    entries = photos.build_ingredients(
        source, out, photos.ingredients(DATA), {"paneer": "Paneer"}
    )

    assert [(e.ingredient_id, e.alt, e.sizes) for e in entries] == [
        ("paneer", "Paneer", [400, 800])
    ]
    folder = out / entries[0].folder()
    assert entries[0].folder().startswith("ingredients/paneer/")
    with Image.open(folder / "800.webp") as built:
        # No pixel as bright as the sparkle is left.
        assert sum(built.convert("L").histogram()[100:]) == 0
    assert (
        json.loads((out / "manifest.json").read_text())[0]["ingredient_id"] == "paneer"
    )


def test_a_tall_or_nearly_square_picture_stops_the_ingredient_build(
    photos: ModuleType, tmp_path: Path
) -> None:
    source = tmp_path / "in"
    source.mkdir()
    for size in ((768, 1408), (1200, 1024)):
        Image.new("RGB", size).save(source / "onion.png")
        with pytest.raises(photos.PhotoError, match="neither square nor wide"):
            photos.build_ingredients(source, tmp_path / "out", {"onion": "onion"}, {})


def test_a_wide_ingredient_picture_keeps_its_centre_clear_of_the_sparkle(
    photos: ModuleType, tmp_path: Path
) -> None:
    picture = Image.new("RGB", (1408, 768), (40, 40, 40))
    # The tool's mark sits in the bottom-right corner of a wide picture.
    picture.paste((255, 255, 255), (1270, 630, 1330, 700))
    # And the ingredient in the middle.
    picture.paste((200, 60, 60), (680, 360, 728, 408))
    square = photos.ingredient_square(picture)

    assert square.size == (768, 768)
    assert (255, 255, 255) not in {c for _, c in square.getcolors(1_000_000) or []}
    assert square.getpixel((384, 384)) == (200, 60, 60)

    source = tmp_path / "in"
    source.mkdir()
    picture.save(source / "onion.png")
    (entry,) = photos.build_ingredients(
        source, tmp_path / "out", {"onion": "onion"}, {"onion": "Onion"}
    )
    assert entry.notes[0] == "cropped centre of 1408x768"


def without_photos(catalog: str) -> str:
    """The real catalog with its photo lines taken out, as a clean start."""
    return "\n".join(
        line for line in catalog.split("\n") if not line.startswith("image = ")
    )


def test_apply_writes_and_replaces_ingredient_image_lines(
    photos: ModuleType, tmp_path: Path
) -> None:
    catalog = tmp_path / "ingredients.v1.toml"
    catalog.write_text(without_photos((DATA / "ingredients.v1.toml").read_text()))
    entry = photos.Entry(
        recipe_id="",
        name="Paneer",
        source="paneer.png",
        version="0123456789ab",
        sizes=[400, 800],
        alt="Paneer",
        ingredient_id="paneer",
    )

    assert photos.apply_ingredients([entry], catalog) == 1
    newer = dataclasses.replace(entry, version="ba9876543210")
    assert photos.apply_ingredients([newer], catalog) == 1

    rows = tomllib.loads(catalog.read_text())["ingredient"]
    paneer = next(row for row in rows if row["id"] == "paneer")
    assert paneer["image"] == {
        "version": "ba9876543210",
        "sizes": [400, 800],
        "alt": "Paneer",
    }
    assert sum("image" in row for row in rows) == 1
    assert load_catalog(tmp_path).by_id["paneer"].image is not None
    # The file stays in canonical form (ADR-0028 phase 0), new line included.
    text = catalog.read_text()
    assert format_catalog_file("ingredients.v1.toml", tomllib.loads(text)) == text


def test_apply_replaces_an_ingredient_image_line_wherever_it_is(
    photos: ModuleType, tmp_path: Path
) -> None:
    catalog = tmp_path / "ingredients.v1.toml"
    text = without_photos((DATA / "ingredients.v1.toml").read_text())
    old = 'image = { version = "0123456789ab", sizes = [400, 800], alt = "Old" }'
    above = f'id = "paneer"\n{old}'
    catalog.write_text(text.replace('id = "paneer"', above, 1))
    entry = photos.Entry(
        recipe_id="",
        name="Paneer",
        source="paneer.png",
        version="ba9876543210",
        sizes=[400, 800],
        alt="Paneer",
        ingredient_id="paneer",
    )

    assert photos.apply_ingredients([entry], catalog) == 1

    rows = tomllib.loads(catalog.read_text())["ingredient"]
    paneer = next(row for row in rows if row["id"] == "paneer")
    assert paneer["image"]["version"] == "ba9876543210"
    assert catalog.read_text().count("image = ") == 1


def test_an_ingredient_crop_leaves_the_sparkle_out_with_a_margin(
    photos: ModuleType,
) -> None:
    for side in (1024, 2048):
        picture = Image.new("RGB", (side, side), (40, 40, 40))
        mark = (round(0.835 * side), round(0.93 * side))
        picture.paste((255, 255, 255), (mark[0], mark[0], mark[1], mark[1]))
        square = photos.ingredient_square(picture)
        assert square.getextrema() == ((40, 40), (40, 40), (40, 40))
        # At least 1 % of the side between the crop's edge and the mark.
        assert mark[0] - round(photos.INGREDIENT_CROP[1] * side) >= side // 100


class FakeAdmin:
    """The admin's API as the photo token sees it, recorded call by call."""

    def __init__(self, drafts: dict[str, Any] | None = None) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.drafts = drafts or {}

    def call(self, method: str, path: str, body: object = None) -> Any:
        self.calls.append((method, path, body))
        parts = path.strip("/").split("/")
        if (method, path) == ("POST", "/api/changesets"):
            return {"id": "c0ffee00-0000-4000-8000-000000000001"}
        if method == "GET" and parts[-1] == "draft":
            return self.drafts.get(parts[2])
        if method == "POST" and parts[-1] == "draft":
            return {"version": 7}
        if method == "GET" and len(parts) == 3:
            return {"document": {"name": "Dish", "image": {"version": "old"}}}
        if parts[-1] == "submit":
            return {"status": "submitted"}
        return None


def test_apply_admin_sends_one_changeset_of_photo_only_drafts(
    photos: ModuleType, tmp_path: Path
) -> None:
    out = tmp_path / "Redo 400"
    out.mkdir()
    photos.write_manifest(
        out,
        [
            photos.Entry(
                JOLLOF, "Jollof Rice", "x", "abcdef012345", [400, 800], "Rice"
            ),
            photos.Entry(BOBOTIE, "Bobotie", "y", "0123456789ab", [400, 800], "Bake"),
        ],
    )
    admin = FakeAdmin({BOBOTIE: {"version": 3, "changeset_id": None}})

    sent = photos.apply_admin(out, admin)

    assert (sent.recipes, sent.passed) == (2, True)
    changeset = "c0ffee00-0000-4000-8000-000000000001"
    assert admin.calls[0] == ("POST", "/api/changesets", {"title": "Photos: Redo 400"})
    saves = [c for c in admin.calls if c[0] == "PUT"]
    assert [path for _, path, _ in saves] == [
        f"/api/recipes/{JOLLOF}/draft/7",
        f"/api/recipes/{BOBOTIE}/draft/3",
    ]
    assert saves[0][2] == {
        "document": {
            "name": "Dish",
            "image": {"version": "abcdef012345", "sizes": [400, 800], "alt": "Rice"},
        }
    }
    added = [c for c in admin.calls if c[1].endswith("/recipes") and c[0] == "POST"]
    assert [body for _, _, body in added] == [
        {"recipe_id": JOLLOF},
        {"recipe_id": BOBOTIE},
    ]
    assert admin.calls[-1] == ("POST", f"/api/changesets/{changeset}/submit", {})


def test_apply_admin_refuses_what_it_should_not_send(
    photos: ModuleType, tmp_path: Path
) -> None:
    out = tmp_path / "set"
    out.mkdir()
    entry = photos.Entry(BOBOTIE, "Bobotie", "y", "0123456789ab", [400, 800], "Bake")
    photos.write_manifest(out, [entry])
    busy = FakeAdmin({BOBOTIE: {"version": 3, "changeset_id": "another"}})
    with pytest.raises(photos.PhotoError, match="in changeset another"):
        photos.apply_admin(out, busy)
    assert not [c for c in busy.calls if c[0] == "PUT"]

    photos.write_manifest(out, [dataclasses.replace(entry, alt=" ")])
    with pytest.raises(photos.PhotoError, match="fill in alt"):
        photos.apply_admin(out, FakeAdmin())

    photos.write_manifest(
        out, [dataclasses.replace(entry, recipe_id="", ingredient_id="paneer")]
    )
    with pytest.raises(photos.PhotoError, match="ingredient photos"):
        photos.apply_admin(out, FakeAdmin())


def test_the_photo_token_goes_only_to_the_admin(photos: ModuleType) -> None:
    for url in ("http://admin.stovekin.app", "https://evil.example", ""):
        with pytest.raises(photos.PhotoError, match="only ever sent to"):
            photos.HttpAdmin(url, "id.access", "secret")
    assert photos.HttpAdmin(photos.ADMIN_URL + "/", "i", "s").url == photos.ADMIN_URL


def test_the_photo_token_never_follows_a_redirect(photos: ModuleType) -> None:
    """urllib would copy the token's headers onto a redirect to any host."""
    import http.server
    import threading

    seen: list[str | None] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.headers.get("CF-Access-Client-Secret"))
            if self.path == "/api/me":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{port}/elsewhere")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args: object) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        admin = photos.HttpAdmin(photos.ADMIN_URL, "id.access", "s3cret")
        admin.url = f"http://127.0.0.1:{port}"  # the opener is what is tested
        with pytest.raises(photos.PhotoError, match="redirect"):
            admin.call("GET", "/api/me")
    finally:
        server.shutdown()
        server.server_close()
    assert seen == ["s3cret"]  # the first request only; the redirect never went


def test_apply_admin_carries_on_with_an_open_changeset(
    photos: ModuleType, tmp_path: Path
) -> None:
    out = tmp_path / "set"
    out.mkdir()
    entry = photos.Entry(BOBOTIE, "Bobotie", "y", "0123456789ab", [400, 800], "Bake")
    photos.write_manifest(out, [entry])
    earlier = "c0ffee00-0000-4000-8000-0000000000aa"
    admin = FakeAdmin({BOBOTIE: {"version": 3, "changeset_id": earlier}})

    with pytest.raises(photos.PhotoError, match=f"--changeset {earlier}"):
        photos.apply_admin(out, admin)

    admin = FakeAdmin({BOBOTIE: {"version": 3, "changeset_id": earlier}})
    sent = photos.apply_admin(out, admin, changeset=earlier)
    assert sent.changeset == earlier
    assert not [c for c in admin.calls if c[1] == "/api/changesets"]
    assert admin.calls[-1] == ("POST", f"/api/changesets/{earlier}/submit", {})
