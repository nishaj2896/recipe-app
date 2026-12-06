"""Match scoring, in integer quarter units (ADR-0003 rules 1, 4 and 8)."""

import math
from fractions import Fraction

# Bump whenever the weights, the score formula, the tiers or the sort key
# change (ADR-0003 rule 9), and add a row to SCORING_FINGERPRINTS in the tests.
# 2: fit with the mood screen leads the sort key (ADR-0012 rule 6).
# 3: a picked mood counts double in fit and no longer filters, so every
#    recipe in the mood leads the deck (ADR-0012 rule 19).
SCORING_VERSION = 3

# Weights in quarter units: 4 is 1.0, 2 is 0.5, 1 is 0.25 (ADR-0003 rule 1).
MAIN = 4
SUPPORTING = 2
EXCLUDED_STAPLE = 1


def score_int(matched_q: int, core_q: int) -> int:
    """The scored-tier sort value: match ratio times log10(matched weight + 1)."""
    _check(matched_q, core_q)
    composite = float(Fraction(matched_q, core_q)) * math.log10(matched_q / 4 + 1)
    return round(composite * 1_000_000)


def score_triangle(max_core_q: int) -> list[int]:
    """score_int for every 1 <= matched_q <= core_q <= max_core_q, core_q-major.

    Postgres ranks by indexing it, 1-based, at
    core_q * (core_q - 1) // 2 + matched_q, so the formula stays here
    (ADR-0007 rule 2).
    """
    return [
        score_int(matched_q, core_q)
        for core_q in range(1, max_core_q + 1)
        for matched_q in range(1, core_q + 1)
    ]


def match_tenths(matched_q: int, core_q: int) -> int:
    """The match percentage in tenths, rounded half up with integers only."""
    _check(matched_q, core_q)
    return (matched_q * 2000 + core_q) // (2 * core_q)


def _check(matched_q: int, core_q: int) -> None:
    # Only a caller bug gets here: the scored tier always has a match.
    if not 1 <= matched_q <= core_q:
        raise ValueError(f"need 1 <= matched_q <= core_q, got {matched_q} and {core_q}")
