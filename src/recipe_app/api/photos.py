"""Where a recipe's photo is (ADR-0021 rules 2 and 5)."""

from dataclasses import dataclass
from uuid import UUID

from recipe_app.api.schemas import RecipeImage, RecipeImageSize
from recipe_app.domain.image import Image
from recipe_app.infra.config import MEDIA_URL

MAIN_WIDTH = 800


@dataclass(frozen=True, slots=True)
class PhotoLinks:
    """Builds every photo URL, so a card and its recipe screen always agree.

    `media_url` is RECIPE_APP_MEDIA_URL: the photo host, or a local stand-in
    in tests. Each file is <media_url>/dishes/<recipe id>/<version>/<width>.webp,
    or ingredients/<ingredient id>/... for an ingredient.
    """

    media_url: str = MEDIA_URL

    def image(self, recipe_id: UUID, image: Image | None) -> RecipeImage | None:
        return self._links(f"dishes/{recipe_id}", image)

    def ingredient_image(
        self, ingredient_id: str, image: Image | None
    ) -> RecipeImage | None:
        """An ingredient's photo, under ingredients/<id>/ (ADR-0021 rule 13)."""
        return self._links(f"ingredients/{ingredient_id}", image)

    def _links(self, path: str, image: Image | None) -> RecipeImage | None:
        if image is None:
            return None
        folder = f"{self.media_url}/{path}/{image.version}"
        sizes = [
            RecipeImageSize(width=width, url=f"{folder}/{width}.webp")
            for width in image.sizes
        ]
        return RecipeImage(
            url=f"{folder}/{MAIN_WIDTH}.webp", alt=image.alt, sizes=sizes
        )
