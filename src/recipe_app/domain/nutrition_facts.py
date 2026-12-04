"""What a recipe's nutrition comes to per serving (ADR-0020 rules 5 and 6).

Kept apart from recipe_app.domain.nutrition, which works the numbers out,
so a Recipe can carry them without importing the calculation.
"""

from dataclasses import dataclass
from enum import StrEnum


class Badge(StrEnum):
    HIGH_PROTEIN = "high-protein"
    SOURCE_OF_PROTEIN = "source-of-protein"
    HIGH_FIBRE = "high-fibre"
    SOURCE_OF_FIBRE = "source-of-fibre"


@dataclass(frozen=True, slots=True)
class NutritionFacts:
    """Per serving, rounded for display (rule 5)."""

    kcal: int
    protein_g: float
    carbs_g: float
    fat_g: float
    fibre_g: float
    sugar_g: float
    badges: tuple[Badge, ...]
    # At least 4.2 mg of iron a serving and 1 mg per 100 kcal (rule 9). Only
    # the "Iron-rich" food rule reads it; the amount itself is never shown.
    iron_rich: bool = False
