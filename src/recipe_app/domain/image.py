"""A photo's record in the data files (ADR-0021 rules 2 and 4), for recipes
and ingredients alike."""

import re
from dataclasses import dataclass

IMAGE_FIELDS = frozenset({"version", "sizes", "alt"})
MAX_ALT_LENGTH = 200
IMAGE_VERSION = re.compile(r"[0-9a-f]{12}")
# Square widths in px (ADR-0021 rule 3): every photo has 400 and 800, and
# 1200 only when its source is big enough.
IMAGE_WIDTHS = (400, 800, 1200)
REQUIRED_IMAGE_WIDTHS = frozenset({400, 800})


@dataclass(frozen=True, slots=True)
class Image:
    """A photo: the version fixed when it was first published, the square
    widths it exists in, and its alt text."""

    version: str
    sizes: tuple[int, ...]
    alt: str


def parse_image(value: object, problems: list[str]) -> Image | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        problems.append("image must be a table")
        return None
    before = len(problems)
    problems.extend(
        f"image: unknown field {name!r}" for name in sorted(set(value) - IMAGE_FIELDS)
    )
    version, sizes, alt = value.get("version"), value.get("sizes"), value.get("alt")
    if not isinstance(version, str) or not IMAGE_VERSION.fullmatch(version):
        problems.append("image version must be 12 lowercase hex characters")
    if not _known_sizes(sizes):
        problems.append(
            "image sizes must be ascending, from "
            f"{', '.join(map(str, IMAGE_WIDTHS))}, and include 400 and 800"
        )
    if not isinstance(alt, str) or not alt.strip() or len(alt) > MAX_ALT_LENGTH:
        problems.append(f"image alt must be 1 to {MAX_ALT_LENGTH} characters")
    if len(problems) > before:
        return None
    return Image(version=version, sizes=tuple(sizes), alt=alt)  # type: ignore[arg-type]  # checked


def _known_sizes(sizes: object) -> bool:
    if not isinstance(sizes, list) or not all(
        type(width) is int and width in IMAGE_WIDTHS for width in sizes
    ):
        return False
    return sizes == sorted(set(sizes)) and set(sizes) >= REQUIRED_IMAGE_WIDTHS
