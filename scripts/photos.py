#!/usr/bin/env python3
"""Publishes dish photos to Cloudflare R2 (ADR-0021).

Three steps, each safe to run again, and a check:

    uv run python scripts/photos.py build ~/Downloads/"Set 7" --out /tmp/set7
    uv run python scripts/photos.py upload /tmp/set7 --account-id <id>
    uv run python scripts/photos.py apply /tmp/set7
    uv run python scripts/photos.py check

Ingredient photos for the Pantry's shelves (ADR-0021 rule 13) take the same
steps, with `build --ingredients`: each picture is matched by the ingredient
id its prompt gives (`paneer.png`), the square is cropped in clear of the
image tool's corner mark, and `apply` writes the image line into
data/ingredients.v1.toml. Their files live under ingredients/<id>/.

`build` matches each picture to its recipe by file name (`paneer-bhurji.png`,
or `paneer-bhurji-2.png` for a redo), crops a square that leaves out the
image tool's watermark corner, and writes the sizes as WebP under the
output folder with a `manifest.json`. Nothing leaves the computer. Look
through the folder before uploading. `--x0 slug=326` moves one crop's left
edge by hand.

`upload` puts each original in `stovekin-photo-originals` and each size in
`stovekin-photos` with a one-year immutable cache header. Every write is
conditional (`If-None-Match: *`), so nothing is ever overwritten: a file
already there with the same bytes is skipped, a different one stops the
run. It then downloads every new URL from the photo host once and checks
it. The key is read from the macOS Keychain (`security`), never from a file
or the command line. `--dry-run` shows what would happen and uploads nothing.

`apply` sends each photo, with its alt text, to where it lives now. A
recipe that had no photo gets the alt text from the manifest, which `build`
leaves empty for you to fill in.

Recipe photos go to the recipe admin, since recipes live in the database
(ADR-0028 rule 8, phase 3a): one changeset titled after the folder, a draft
per recipe that changes only `image`, and a submit, so the changeset waits
in the admin for review and publish. It signs in with the photo script's own
Cloudflare Access service token, read from the Keychain like the R2 key.
That token can change nothing but a recipe's photo. Ingredient photos are
still written into `data/ingredients.v1.toml`, as `image = { version, sizes,
alt }`, until the catalog moves (phase 3b).

`check` asks the photo host for every size of every recipe's photo (a HEAD
request, so nothing is downloaded) and lists each one that is missing, is
not WebP, or lacks the one-year immutable cache header. It needs no key, so
CI runs it every night (ADR-0021 rule 9). Requests are spaced out to stay
under the host's rate limit.
"""

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from PIL import Image as PILImage

from recipe_app.domain.normalization import search_key
from recipe_app.infra.data import load_catalog, load_recipe_book

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MANIFEST = "manifest.json"

PHOTOS_BUCKET = "stovekin-photos"
ORIGINALS_BUCKET = "stovekin-photo-originals"
MEDIA_URL = "https://images.stovekin.app"
CACHE_CONTROL = "public, max-age=31536000, immutable"
KEYCHAIN_ACCOUNT = "stovekin"
KEYCHAIN_KEY_ID = "stovekin-r2-photos-access-key-id"
KEYCHAIN_SECRET = "stovekin-r2-photos-secret-access-key"  # noqa: S105  a Keychain item name, not a secret
KEYCHAIN_ADMIN_ID = "stovekin-admin-photos-client-id"
KEYCHAIN_ADMIN_SECRET = "stovekin-admin-photos-client-secret"  # noqa: S105  a Keychain item name, not a secret
ADMIN_URL = "https://admin.stovekin.app"

# ADR-0021 rule 3: width -> largest file in bytes.
BUDGETS = {400: 60_000, 800: 150_000, 1200: 300_000}
REQUIRED = (400, 800)
QUALITIES = range(90, 55, -5)
SOURCE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
CONTENT_TYPES[".webp"] = "image/webp"
# The image tool's sparkle sits in the bottom-right corner, about 144 px in
# from the right edge of a 1408 px wide picture: a landscape crop keeps its
# right edge at least this share of the width away from it.
WATERMARK_SHARE = 156 / 1408
REDO = re.compile(r"-\d+$")


class PhotoError(Exception):
    """A problem a person must fix; the run stops with this message."""


# --- build -----------------------------------------------------------------


@dataclass
class Entry:
    """One photo in a manifest: its recipe, version and files."""

    recipe_id: str
    name: str
    source: str
    version: str
    sizes: list[int]
    alt: str
    original: str | None = None
    notes: list[str] = field(default_factory=list)
    # Set for an ingredient's photo; recipe_id is then empty (ADR-0021 rule 13).
    ingredient_id: str | None = None

    def folder(self) -> str:
        if self.ingredient_id:
            return f"ingredients/{self.ingredient_id}/{self.version}"
        return f"dishes/{self.recipe_id}/{self.version}"


def slug(name: str) -> str:
    """The `save as` name a prompt gives a dish: "Momos (chicken)" -> momos-chicken."""
    return search_key(name).replace(" ", "-")


@dataclass(frozen=True)
class Dish:
    id: UUID
    name: str
    alt: str | None


def dishes(data_dir: Path = DATA_DIR) -> dict[str, Dish]:
    """Every recipe by slug, with the alt text of the photo it has now."""
    book = load_recipe_book(load_catalog(data_dir), data_dir)
    found: dict[str, Dish] = {}
    for recipe in book.recipes:
        content = book.content.get(recipe.id)
        image = content.image if content else None
        found[slug(recipe.name)] = Dish(
            recipe.id, recipe.name, image.alt if image else None
        )
    return found


def match(stem: str, by_slug: dict[str, Dish]) -> Dish | None:
    """paneer-bhurji, or paneer-bhurji-2 for a redo; None if no recipe fits."""
    name = slug(stem.replace("_", " "))
    if name in by_slug:
        return by_slug[name]
    return by_slug.get(REDO.sub("", name))


def crop_box(
    picture: PILImage.Image, x0: int | None = None
) -> tuple[int, int, int, int]:
    """The square to keep: as tall as the picture, centred on the colourful
    part (the dish, not the plain table), and clear of the watermark."""
    width, height = picture.size
    side = min(width, height)
    if width <= height:
        top = (height - side) // 2
        return (0, top, side, top + side)
    limit = max(0, min(width - side, int(width * (1 - WATERMARK_SHARE)) - side))
    if x0 is None:
        x0 = round(_colour_centre(picture) - side / 2)
    x0 = max(0, min(x0, limit))
    return (x0, 0, x0 + side, side)


def _colour_centre(picture: PILImage.Image) -> float:
    """x of the saturation-weighted centre: the dish is colourful, the table
    and background mostly are not."""
    width = 128
    height = max(1, width * picture.height // picture.width)
    small = picture.convert("RGB").resize((width, height)).convert("HSV")
    saturation = small.getchannel("S").tobytes()
    weights = [sum(saturation[x::width]) for x in range(width)]
    total = sum(weights)
    if total == 0:
        return picture.width / 2
    centre = sum(x * w for x, w in enumerate(weights)) / total
    return (centre + 0.5) * picture.width / width


def encode(square: PILImage.Image, width: int) -> bytes:
    """A width x width WebP under its budget, at the best quality that fits."""
    resized = square.resize((width, width), PILImage.Resampling.LANCZOS)
    for quality in QUALITIES:
        out = io.BytesIO()
        resized.save(out, "WEBP", quality=quality, method=6)
        if out.tell() <= BUDGETS[width]:
            return out.getvalue()
    raise PhotoError(f"cannot fit {width} px under {BUDGETS[width]} bytes")


def widths_for(side: int) -> list[int]:
    """400 and 800 always; 1200 only from a source that tall (ADR-0021 rule 3)."""
    return [w for w in BUDGETS if w in REQUIRED or side >= w]


def build(
    source_dir: Path,
    out: Path,
    by_slug: dict[str, Dish],
    offsets: dict[str, int] | None = None,
) -> list[Entry]:
    """New pictures from the image tool: crop, size, and write a manifest.

    Each picture is versioned by its own hash, so it is always a new version:
    ADR-0021 rule 2's case of an original found later for an existing photo is
    not handled here."""
    offsets = offsets or {}
    entries: list[Entry] = []
    seen: dict[UUID, str] = {}
    for path in sorted(source_dir.iterdir()):
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        dish = match(path.stem, by_slug)
        if dish is None:
            print(f"SKIP {path.name}: no recipe with this name", file=sys.stderr)
            continue
        if dish.id in seen:
            raise PhotoError(f"{path.name} and {seen[dish.id]} are both {dish.name}")
        seen[dish.id] = path.name
        raw = path.read_bytes()
        version = hashlib.sha256(raw).hexdigest()[:12]
        with PILImage.open(io.BytesIO(raw)) as picture:
            picture.load()
            # Keyed on the recipe, not the file: chicken-65 is a name, not a redo.
            box = crop_box(picture, offsets.get(slug(dish.name)))
            square = picture.convert("RGB").crop(box)
            shape = f"{picture.width}x{picture.height}"
        original = f"original{path.suffix.lower()}"
        entry = Entry(
            recipe_id=str(dish.id),
            name=dish.name,
            source=str(path),
            version=version,
            sizes=widths_for(square.width),
            alt=dish.alt or "",
            original=original,
            notes=[f"crop x0={box[0]} of {shape}"],
        )
        folder = out / entry.folder()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / original).write_bytes(raw)
        for width in entry.sizes:
            (folder / f"{width}.webp").write_bytes(encode(square, width))
        entries.append(entry)
    unused = sorted(set(offsets) - {slug(e.name) for e in entries})
    if unused:
        raise PhotoError(f"--x0 for no picture in this set: {', '.join(unused)}")
    write_manifest(out, entries)
    return entries


# The image tool puts its sparkle 83.5 % to 93 % of the way along both sides
# of a square picture. An ingredient photo keeps the centred square from 18 %
# to 82 %: clear of the mark with a margin, and a tighter frame than the
# prompt's, which suits a small tile (ADR-0021 rule 13). A wide picture
# (the tool's 1408 x 768) frames the ingredient at the full height and puts
# the sparkle in its far bottom-right corner, so it keeps the centred square
# as tall as the picture, which leaves the mark out by a wide margin.
INGREDIENT_CROP = (0.18, 0.82)
# A wide picture is at least this much wider than tall (1408 / 768 = 1.83).
WIDE = 1.5


def ingredient_square(picture: PILImage.Image) -> PILImage.Image:
    rgb = picture.convert("RGB")
    if picture.width >= WIDE * picture.height:
        left = (picture.width - picture.height) // 2
        return rgb.crop((left, 0, left + picture.height, picture.height))
    side = min(picture.size)
    start, end = (round(share * side) for share in INGREDIENT_CROP)
    return rgb.crop((start, start, end, end))


def ingredients(data_dir: Path = DATA_DIR) -> dict[str, str]:
    """Every live ingredient's id, by id and by its name's slug -> id."""
    catalog = load_catalog(data_dir)
    found: dict[str, str] = {}
    for item in catalog.by_id.values():
        if not item.retired:
            found[item.id] = item.id
            found.setdefault(slug(item.name), item.id)
    return found


def build_ingredients(
    source_dir: Path, out: Path, by_name: dict[str, str], names: dict[str, str]
) -> list[Entry]:
    """Ingredient pictures: a square cropped in, clear of the corner mark.

    `by_name` maps a file stem (an id, or a name's slug) to the id; `names`
    gives each id's display name, which is also its alt text."""
    entries: list[Entry] = []
    seen: dict[str, str] = {}
    for path in sorted(source_dir.iterdir()):
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        stem = slug(path.stem.replace("_", " "))
        ingredient_id = by_name.get(stem) or by_name.get(REDO.sub("", stem))
        if ingredient_id is None:
            print(f"SKIP {path.name}: no ingredient with this name", file=sys.stderr)
            continue
        if ingredient_id in seen:
            raise PhotoError(
                f"{path.name} and {seen[ingredient_id]} are both {ingredient_id}"
            )
        seen[ingredient_id] = path.name
        raw = path.read_bytes()
        version = hashlib.sha256(raw).hexdigest()[:12]
        with PILImage.open(io.BytesIO(raw)) as picture:
            picture.load()
            square_ish = abs(picture.width - picture.height) <= picture.width // 50
            if not (square_ish or picture.width >= WIDE * picture.height):
                raise PhotoError(
                    f"{path.name} is {picture.width}x{picture.height},"
                    " neither square nor wide"
                )
            square = ingredient_square(picture)
            kept = "centre" if not square_ish else str(INGREDIENT_CROP)
            notes = [f"cropped {kept} of {picture.width}x{picture.height}"]
            if square.width < max(REQUIRED):
                # Every photo has an 800 px file (rule 3); a 1024 px picture's
                # crop is enlarged a little to make it. Generate at 2K to avoid it.
                notes.append(f"enlarged from {square.width} px to make 800 px")
                print(
                    f"NOTE {path.name}: enlarged from {square.width} px",
                    file=sys.stderr,
                )
        original = f"original{path.suffix.lower()}"
        entry = Entry(
            recipe_id="",
            name=names[ingredient_id],
            source=str(path),
            version=version,
            sizes=widths_for(square.width),
            alt=names[ingredient_id],
            original=original,
            notes=notes,
            ingredient_id=ingredient_id,
        )
        folder = out / entry.folder()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / original).write_bytes(raw)
        for width in entry.sizes:
            (folder / f"{width}.webp").write_bytes(encode(square, width))
        entries.append(entry)
    write_manifest(out, entries)
    return entries


def write_manifest(out: Path, entries: Sequence[Entry]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    body = json.dumps([asdict(e) for e in entries], indent=2, ensure_ascii=False)
    (out / MANIFEST).write_text(body + "\n")


def read_manifest(out: Path) -> list[Entry]:
    return [Entry(**row) for row in json.loads((out / MANIFEST).read_text())]


# --- upload ----------------------------------------------------------------


class Bucket(Protocol):
    """The two calls upload needs; R2 in real runs, a dict in tests."""

    def put_new(self, key: str, body: bytes, content_type: str) -> bool:
        """Write only if the name is free; False if it was taken."""
        ...

    def read(self, key: str) -> bytes: ...


@dataclass(frozen=True)
class Upload:
    bucket: str
    key: str
    path: Path
    content_type: str


def planned(out: Path, entries: Sequence[Entry]) -> list[Upload]:
    uploads: list[Upload] = []
    for entry in entries:
        folder = out / entry.folder()
        if entry.original:
            uploads.append(
                Upload(
                    ORIGINALS_BUCKET,
                    f"{entry.folder()}/{entry.original}",
                    folder / entry.original,
                    CONTENT_TYPES[Path(entry.original).suffix],
                )
            )
        uploads.extend(
            Upload(
                PHOTOS_BUCKET,
                f"{entry.folder()}/{width}.webp",
                folder / f"{width}.webp",
                "image/webp",
            )
            for width in entry.sizes
        )
    return uploads


def upload(
    out: Path,
    buckets: dict[str, Bucket],
    fetch: Callable[[str], tuple[int, dict[str, str], bytes]],
    media_url: str = MEDIA_URL,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Upload every file in the manifest; (written, already there)."""
    entries = read_manifest(out)
    written = skipped = 0
    for item in planned(out, entries):
        body = item.path.read_bytes()
        if dry_run:
            print(f"would put {item.bucket}/{item.key} ({len(body)} bytes)")
            continue
        if buckets[item.bucket].put_new(item.key, body, item.content_type):
            written += 1
            print(f"put {item.bucket}/{item.key}")
        elif buckets[item.bucket].read(item.key) == body:
            skipped += 1
        else:
            raise PhotoError(
                f"{item.bucket}/{item.key} already holds a different file; "
                "a new picture needs a new version (ADR-0021 rule 2)"
            )
        if item.bucket == PHOTOS_BUCKET:
            check_live(f"{media_url}/{item.key}", body, fetch)
    return written, skipped


def check_live(
    url: str, body: bytes, fetch: Callable[[str], tuple[int, dict[str, str], bytes]]
) -> None:
    status, headers, got = fetch(url)
    lower = {k.lower(): v for k, v in headers.items()}
    problems = []
    if status != 200:
        problems.append(f"status {status}")
    if lower.get("content-type") != "image/webp":
        problems.append(f"content-type {lower.get('content-type')!r}")
    if "immutable" not in lower.get("cache-control", ""):
        problems.append(f"cache-control {lower.get('cache-control')!r}")
    if status == 200 and got != body:
        problems.append("bytes differ from the upload")
    if problems:
        raise PhotoError(f"{url}: " + ", ".join(problems))


class R2Bucket:
    """One R2 bucket through its S3 API (boto3, imported only for real runs)."""

    def __init__(self, client: Any, name: str) -> None:
        self._client, self._name = client, name

    def put_new(self, key: str, body: bytes, content_type: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self._client.put_object(
                Bucket=self._name,
                Key=key,
                Body=body,
                ContentType=content_type,
                CacheControl=CACHE_CONTROL,
                IfNoneMatch="*",
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in (
                "PreconditionFailed",
                "412",
            ):
                return False
            raise
        return True

    def read(self, key: str) -> bytes:
        response = self._client.get_object(Bucket=self._name, Key=key)
        data: bytes = response["Body"].read()
        return data


def keychain(service: str) -> str:
    """A secret from the macOS Keychain, saved as the set-up guide says."""
    try:
        result = subprocess.run(  # noqa: S603  fixed program, no shell
            [
                "/usr/bin/security",
                "find-generic-password",
                "-a",
                KEYCHAIN_ACCOUNT,
                "-s",
                service,
                "-w",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        raise PhotoError(
            f"no Keychain item {service!r}; see the R2 photos set-up guide, step 7"
        ) from None
    return result.stdout.strip()


def r2_buckets(account_id: str) -> dict[str, Bucket]:
    import boto3
    from botocore.config import Config

    if not re.fullmatch(r"[0-9a-f]{32}", account_id):
        raise PhotoError("--account-id must be 32 hex characters")
    client = boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=keychain(KEYCHAIN_KEY_ID),
        aws_secret_access_key=keychain(KEYCHAIN_SECRET),
        region_name="auto",
        # botocore 1.36+ adds CRC checksums to every put by default; R2 has not
        # always accepted them, and Cloudflare's boto3 example sends them only
        # when an operation requires one.
        config=Config(
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )
    return {name: R2Bucket(client, name) for name in (PHOTOS_BUCKET, ORIGINALS_BUCKET)}


def http_fetch(url: str, method: str = "GET") -> tuple[int, dict[str, str], bytes]:
    if not url.startswith("https://"):
        raise PhotoError(f"refusing to fetch {url}: https only")
    request = urllib.request.Request(  # noqa: S310
        url, headers={"User-Agent": "photos.py"}, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), b""
    except (urllib.error.URLError, TimeoutError) as error:
        raise PhotoError(f"{url}: {error}") from error


# --- check -----------------------------------------------------------------

# The free plan's rate limit allows 100 requests in 10 s from one address;
# this keeps a run near 65.
CHECK_SPACING = 0.15


def published(
    media_url: str = MEDIA_URL,
    data_dir: Path = DATA_DIR,
    recipes_from: Path | None = None,
) -> list[str]:
    """Every photo URL the API hands out: ingredients from the catalog files,
    recipes from `recipes_from` (a data/ layout, such as the private mirror's,
    since recipes live in the database) or else from `data_dir`."""
    catalog = load_catalog(data_dir)
    book = load_recipe_book(catalog, recipes_from or data_dir)
    dishes_ = [
        f"{media_url}/dishes/{recipe_id}/{content.image.version}/{width}.webp"
        for recipe_id, content in sorted(book.content.items())
        if content.image is not None
        for width in content.image.sizes
    ]
    return dishes_ + [
        f"{media_url}/ingredients/{item.id}/{item.image.version}/{width}.webp"
        for item in sorted(catalog.by_id.values(), key=lambda item: item.id)
        if item.image is not None
        for width in item.image.sizes
    ]


def check(
    urls: Sequence[str],
    head: Callable[[str], tuple[int, dict[str, str], bytes]],
    pause: Callable[[], None] = lambda: time.sleep(CHECK_SPACING),
) -> list[str]:
    """One line per URL the host serves wrongly; empty when all are fine."""
    problems = []
    for url in urls:
        try:
            status, headers, _ = head(url)
        except PhotoError:
            pause()  # one retry: a network blip is not a missing photo
            try:
                status, headers, _ = head(url)
            except PhotoError as error:
                problems.append(str(error))
                pause()
                continue
        lower = {k.lower(): v for k, v in headers.items()}
        if status != 200:
            problems.append(f"{url}: status {status}")
        elif lower.get("content-type") != "image/webp":
            problems.append(f"{url}: content-type {lower.get('content-type')!r}")
        elif "immutable" not in lower.get("cache-control", ""):
            problems.append(f"{url}: cache-control {lower.get('cache-control')!r}")
        pause()
    return problems


# --- apply -----------------------------------------------------------------


def image_line(entry: Entry) -> str:
    sizes = ", ".join(str(w) for w in entry.sizes)
    alt = json.dumps(entry.alt, ensure_ascii=False)
    return f'image = {{ version = "{entry.version}", sizes = [{sizes}], alt = {alt} }}'


def apply(
    out: Path,
    recipes_dir: Path = DATA_DIR / "recipes",
    catalog_file: Path = DATA_DIR / "ingredients.v1.toml",
) -> int:
    """Write each manifest entry's image line into its recipe, or its
    ingredient's catalog entry; the count."""
    entries = read_manifest(out)
    if any(e.ingredient_id for e in entries):
        return apply_ingredients(entries, catalog_file)
    if missing := [e.name for e in entries if not e.alt.strip()]:
        raise PhotoError("fill in alt in the manifest for: " + ", ".join(missing))
    wanted = {e.recipe_id: image_line(e) for e in entries}
    done: set[str] = set()
    for path in sorted(recipes_dir.glob("*.toml")):
        lines = path.read_text().split("\n")
        changed = _apply_lines(lines, wanted, done)
        if changed:
            path.write_text("\n".join(lines))
    if left := set(wanted) - done:
        raise PhotoError(f"no recipe found for {sorted(left)}")
    return len(done)


def _apply_lines(lines: list[str], wanted: dict[str, str], done: set[str]) -> bool:
    changed = False
    current: str | None = None
    placed = False
    for index, line in enumerate(lines):
        if line.startswith("[[recipe]]"):
            current, placed = None, False
        elif line.startswith("id = ") and current is None:
            current = line.split('"')[1]
        elif current in wanted and not placed:
            if line.startswith("image = "):
                lines[index] = wanted[current]
            elif line.startswith("cuisine = "):
                # Where the canonical form puts it (ADR-0028 phase 0): after
                # the times and plan_ahead, before cuisine.
                lines.insert(index, wanted[current])
            else:
                continue
            placed, changed = True, True
            done.add(current)
    return changed


def apply_ingredients(entries: Sequence[Entry], catalog_file: Path) -> int:
    """Write each image line into its [[ingredient]] table: in place of an
    image line already there, wherever it is, or else after `category`."""
    wanted = {e.ingredient_id: image_line(e) for e in entries if e.ingredient_id}
    lines = catalog_file.read_text().split("\n")
    starts = [n for n, line in enumerate(lines) if line.startswith("[[")]
    done: set[str] = set()
    # Last table first, so an inserted line never moves a table still to do.
    ends = [*starts[1:], len(lines)]
    for start, end in reversed(list(zip(starts, ends, strict=True))):
        if lines[start] != "[[ingredient]]":
            continue
        block = range(start + 1, end)
        found = next((lines[n] for n in block if lines[n].startswith("id = ")), "")
        ingredient_id = found.split('"')[1] if '"' in found else None
        if ingredient_id not in wanted:
            continue
        image = next((n for n in block if lines[n].startswith("image = ")), None)
        category = next((n for n in block if lines[n].startswith("category = ")), None)
        if image is not None:
            lines[image] = wanted[ingredient_id]
        elif category is not None:
            lines.insert(category + 1, wanted[ingredient_id])
        else:
            continue
        done.add(ingredient_id)
    if left := set(wanted) - done:
        raise PhotoError(f"no ingredient found for {sorted(left)}")
    catalog_file.write_text("\n".join(lines))
    return len(done)


# --- apply through the admin (ADR-0028 rule 8) ----------------------------


class Admin(Protocol):
    def call(self, method: str, path: str, body: object = None) -> Any: ...


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """urllib copies every request header, the token's secret included, onto
    a redirect to any host. The admin never redirects its API, so any
    redirect is refused instead of followed."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        raise PhotoError("the admin answered with a redirect; nothing was sent on")


class HttpAdmin:
    """The admin's JSON API, signed in with an Access service token. It
    sends no Origin and no cookie: the admin lets a service token write
    without them (ADR-0028 rule 4). It talks only to the admin's https
    address and never follows a redirect, so the token goes nowhere else."""

    def __init__(self, url: str, client_id: str, client_secret: str) -> None:
        if url.rstrip("/") != ADMIN_URL:
            raise PhotoError(f"the photo token is only ever sent to {ADMIN_URL}")
        self.url = ADMIN_URL
        self._open = urllib.request.build_opener(_NoRedirects()).open
        self.headers = {
            "CF-Access-Client-Id": client_id,
            "CF-Access-Client-Secret": client_secret,
            "Accept": "application/json",
            "User-Agent": "stovekin-photos",
        }

    def call(self, method: str, path: str, body: object = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        headers = dict(self.headers)
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(  # noqa: S310  fixed https admin URL
            self.url + path, data=data, method=method, headers=headers
        )
        try:
            with self._open(request, timeout=60) as response:
                raw = response.read()
                kind = response.headers.get("content-type", "")
        except urllib.error.HTTPError as error:
            raise PhotoError(
                f"{method} {path}: the admin answered {error.code}: {_detail(error)}"
            ) from None
        except urllib.error.URLError as error:
            raise PhotoError(f"{method} {path}: {error.reason}") from None
        if not raw:
            return None
        if "json" not in kind:
            # Access answers a missing or wrong token with its sign-in page.
            raise PhotoError(
                f"{method} {path}: not the admin's answer ({kind or 'no type'}); "
                "check the service token and the admin's Service Auth policy"
            )
        return json.loads(raw)


def _detail(error: urllib.error.HTTPError) -> str:
    try:
        found = json.loads(error.read() or b"{}")
    except ValueError:
        return error.reason
    return str(found.get("detail") or found.get("title") or error.reason)


def _ingredients_only(out: Path) -> bool:
    """Recipe photos go to the admin since recipes live in the database
    (ADR-0028 phase 3a); ingredient photos still go into data/ (phase 3b)."""
    return all(e.ingredient_id for e in read_manifest(out))


def admin_from_keychain() -> HttpAdmin:
    return HttpAdmin(
        ADMIN_URL, keychain(KEYCHAIN_ADMIN_ID), keychain(KEYCHAIN_ADMIN_SECRET)
    )


@dataclass(frozen=True)
class Sent:
    changeset: str
    recipes: int
    passed: bool


def apply_admin(
    out: Path,
    admin: Admin,
    title: str | None = None,
    changeset: str | None = None,
) -> Sent:
    """One changeset with each manifest entry's photo, submitted for review.
    `changeset` carries on with an open one, such as after a run that
    stopped part way."""
    entries = read_manifest(out)
    if any(e.ingredient_id for e in entries):
        raise PhotoError(
            "ingredient photos still go into data/; apply a folder of only those"
        )
    if missing := [e.name for e in entries if not e.alt.strip()]:
        raise PhotoError("fill in alt in the manifest for: " + ", ".join(missing))
    if not entries:
        raise PhotoError("the manifest has no photos")
    if changeset is None:
        created = admin.call(
            "POST",
            "/api/changesets",
            {"title": title or f"Photos: {out.resolve().name}"},
        )
        changeset = str(created["id"])
    for entry in entries:
        recipe = entry.recipe_id
        draft = admin.call("GET", f"/api/recipes/{recipe}/draft")
        if draft is None:
            version = admin.call("POST", f"/api/recipes/{recipe}/draft", {})["version"]
        elif draft["changeset_id"] not in (None, changeset):
            raise PhotoError(
                f"{entry.name} already has a draft in changeset "
                f"{draft['changeset_id']}; to carry on with that one, run again "
                f"with --changeset {draft['changeset_id']}, or withdraw it first"
            )
        else:
            # The token's own draft from a run that stopped part way; the
            # admin refuses a person's draft (409) before anything changes.
            version = draft["version"]
        published = admin.call("GET", f"/api/recipes/{recipe}")
        document = dict(published["document"])
        document["image"] = {
            "version": entry.version,
            "sizes": list(entry.sizes),
            "alt": entry.alt,
        }
        admin.call(
            "PUT", f"/api/recipes/{recipe}/draft/{version}", {"document": document}
        )
        admin.call(
            "POST", f"/api/changesets/{changeset}/recipes", {"recipe_id": recipe}
        )
    detail = admin.call("POST", f"/api/changesets/{changeset}/submit", {})
    passed = detail.get("status") == "submitted"
    return Sent(changeset, len(entries), passed)


# --- command line ----------------------------------------------------------


def _offsets(values: Sequence[str]) -> dict[str, int]:
    offsets: dict[str, int] = {}
    for value in values:
        name, _, number = value.partition("=")
        if not number.isdigit():
            raise PhotoError(f"--x0 takes slug=pixels, got {value!r}")
        offsets[name] = int(number)
    return offsets


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("build", help="crop and size pictures locally")
    make.add_argument("source", type=Path)
    make.add_argument("--out", type=Path, required=True)
    make.add_argument("--x0", action="append", default=[], metavar="SLUG=PX")
    make.add_argument(
        "--ingredients", action="store_true", help="pictures of ingredients"
    )
    send = commands.add_parser("upload", help="upload a built folder to R2")
    send.add_argument("out", type=Path)
    send.add_argument("--account-id", required=True)
    send.add_argument("--media-url", default=MEDIA_URL)
    send.add_argument("--dry-run", action="store_true")
    write = commands.add_parser(
        "apply", help="send recipe photos to the admin; write ingredient lines"
    )
    write.add_argument("out", type=Path)
    write.add_argument("--title", help="the changeset's title")
    write.add_argument("--changeset", help="carry on with this open changeset")
    look = commands.add_parser("check", help="check every photo on the host")
    look.add_argument("--media-url", default=MEDIA_URL)
    look.add_argument(
        "--recipes-from",
        type=Path,
        help="a data/ folder with the published recipes (the mirror's)",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            if args.ingredients:
                names = {i.id: i.name for i in load_catalog(DATA_DIR).by_id.values()}
                entries = build_ingredients(args.source, args.out, ingredients(), names)
            else:
                entries = build(args.source, args.out, dishes(), _offsets(args.x0))
            print(f"built {len(entries)} photos into {args.out}")
        elif args.command == "upload":
            buckets = {} if args.dry_run else r2_buckets(args.account_id)
            written, skipped = upload(
                args.out, buckets, http_fetch, args.media_url, args.dry_run
            )
            print(f"uploaded {written} files, {skipped} already there")
        elif args.command == "apply" and not _ingredients_only(args.out):
            sent = apply_admin(
                args.out, admin_from_keychain(), args.title, args.changeset
            )
            link = f"{ADMIN_URL}/changesets/{sent.changeset}"
            if not sent.passed:
                raise PhotoError(
                    f"sent {sent.recipes} photos, but the checks refused the "
                    f"changeset; see {link}"
                )
            print(f"sent {sent.recipes} photos for review: {link}")
        elif args.command == "apply":
            print(f"wrote {apply(args.out)} image lines")
        else:
            urls = published(args.media_url, recipes_from=args.recipes_from)
            problems = check(urls, lambda url: http_fetch(url, "HEAD"))
            for line in problems:
                print(line, file=sys.stderr)
            if problems:
                raise PhotoError(f"{len(problems)} of {len(urls)} photos are wrong")
            print(f"all {len(urls)} photos are served correctly")
    except PhotoError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
