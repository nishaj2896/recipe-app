"""Where a recipe's photo is (ADR-0021 rules 2 and 5)."""

from dataclasses import dataclass
from uuid import UUID

from recipe_app.api.schemas import RecipeImage, RecipeImageSize
from recipe_app.domain.recipe import Image

# Before the photos move to their host, the web app serves the 800 px files
# from here (ADR-0008 rule 6).
DISHES_PATH = "/dishes"
MAIN_WIDTH = 800


@dataclass(frozen=True, slots=True)
class PhotoLinks:
    """Builds every photo URL, so a card and its recipe screen always agree.

    `media_url` is RECIPE_APP_MEDIA_URL, such as https://images.stovekin.app.
    Without it, only the 800 px file exists, at its old path on the web origin.
    """

    media_url: str | None = None

    def image(self, recipe_id: UUID, image: Image | None) -> RecipeImage | None:
        if image is None:
            return None
        if self.media_url is None:
            url = f"{DISHES_PATH}/{recipe_id}.webp?v={image.version}"
            return RecipeImage(
                url=url,
                alt=image.alt,
                sizes=[RecipeImageSize(width=MAIN_WIDTH, url=url)],
            )
        folder = f"{self.media_url}/dishes/{recipe_id}/{image.version}"
        sizes = [
            RecipeImageSize(width=width, url=f"{folder}/{width}.webp")
            for width in image.sizes
        ]
        return RecipeImage(
            url=f"{folder}/{MAIN_WIDTH}.webp", alt=image.alt, sizes=sizes
        )
