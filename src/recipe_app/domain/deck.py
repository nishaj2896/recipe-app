"""Splitting a ranking into swipe decks (ADR-0003 rule 7)."""

from dataclasses import dataclass

from recipe_app.domain.cursor import Position
from recipe_app.domain.matching import AllStaplesMatch, ScoredMatch
from recipe_app.domain.ranking import Ranking, all_staples_sort_key, scored_sort_key

MAX_DECK_SIZE = 20
MAX_ALL_STAPLES_WITH_SCORED = 2


@dataclass(frozen=True, slots=True)
class Deck:
    """One swipe deck: the scored cards and the all-staples cards it takes
    from the front of each tier.

    The first `in_mood_scored` and `in_mood_all_staples` of them are in the
    picked mood, and every card is dealt in this order: the scored and then
    the all-staples cards in the mood, then the scored and then the
    all-staples cards outside it (ADR-0012 rule 19). With no mood picked
    both counts are 0, so the order is the scored cards, then the rest.
    """

    scored: tuple[ScoredMatch, ...]
    all_staples: tuple[AllStaplesMatch, ...]
    in_mood_scored: int = 0
    in_mood_all_staples: int = 0

    @property
    def cards(self) -> tuple[ScoredMatch | AllStaplesMatch, ...]:
        """Every card in the order it is dealt."""
        scored, all_staples = self.in_mood_scored, self.in_mood_all_staples
        return (
            self.scored[:scored]
            + self.all_staples[:all_staples]
            + self.scored[scored:]
            + self.all_staples[all_staples:]
        )


def build_deck(ranking: Ranking, size: int) -> Deck:
    """Take the next deck: every card in the picked mood before any outside it.

    Each tier sorts by fit first, and a picked mood outweighs everything else
    in fit, so the cards in the mood are the front of each tier. The rule
    below deals that band first; only once both of its tiers are used up does
    the same rule fill what is left of the deck from the rest.

    Within a band: while scored recipes remain, at most 2 all-staples cards
    follow them, but never at the cost of the deck's only scored card. Once
    the scored tier is empty, all-staples cards fill the band's share.
    """
    if not 1 <= size <= MAX_DECK_SIZE:
        raise ValueError(f"need 1 <= size <= {MAX_DECK_SIZE}, got {size}")

    mood_scored = _in_mood(ranking.scored)
    mood_all_staples = _in_mood(ranking.all_staples)
    scored, all_staples = _take(mood_scored, mood_all_staples, size)
    band_left = len(scored) < len(mood_scored) or len(all_staples) < len(
        mood_all_staples
    )
    room = size - len(scored) - len(all_staples)
    if band_left or room == 0:
        return Deck(scored, all_staples, len(scored), len(all_staples))
    rest_scored, rest_all_staples = _take(
        ranking.scored[len(scored) :], ranking.all_staples[len(all_staples) :], room
    )
    return Deck(
        scored + rest_scored,
        all_staples + rest_all_staples,
        len(scored),
        len(all_staples),
    )


def _in_mood[M: (ScoredMatch, AllStaplesMatch)](tier: tuple[M, ...]) -> tuple[M, ...]:
    """The front of a sorted tier that is in the picked mood."""
    count = 0
    for match in tier:
        if not match.in_mood:
            break
        count += 1
    return tier[:count]


def _take(
    scored: tuple[ScoredMatch, ...],
    all_staples: tuple[AllStaplesMatch, ...],
    size: int,
) -> tuple[tuple[ScoredMatch, ...], tuple[AllStaplesMatch, ...]]:
    scored_cap = max(size - MAX_ALL_STAPLES_WITH_SCORED, 1)
    taken = scored[:scored_cap]
    if taken:
        all_staples_cap = min(MAX_ALL_STAPLES_WITH_SCORED, size - len(taken))
    else:
        all_staples_cap = size
    return taken, all_staples[:all_staples_cap]


def resume(ranking: Ranking, after: Position) -> Ranking:
    """Everything strictly after the last card shown in each tier (keyset).

    Hidden recipes vanish from the ranking before this runs, which never moves
    the position, so nothing repeats or goes missing (ADR-0003 rule 9).
    """
    scored = ranking.scored
    if after.scored is not None:
        last = after.scored
        scored = tuple(m for m in scored if scored_sort_key(m) > last)
    all_staples = ranking.all_staples
    if after.all_staples is not None:
        last_staple = after.all_staples
        all_staples = tuple(
            m for m in all_staples if all_staples_sort_key(m) > last_staple
        )
    return Ranking(scored=scored, all_staples=all_staples)


def position_after(deck: Deck, before: Position) -> Position:
    """Where the next deck starts: the last card of each tier, or unchanged."""
    return Position(
        scored=scored_sort_key(deck.scored[-1]) if deck.scored else before.scored,
        all_staples=all_staples_sort_key(deck.all_staples[-1])
        if deck.all_staples
        else before.all_staples,
    )
