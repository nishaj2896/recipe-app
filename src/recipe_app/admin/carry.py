"""Carry a draft's edits onto a newer published version (ADR-0028 rule 3).

A draft is written on top of the version that was published when it was
started (its base). If another version is published meanwhile (during the
parallel run, from Git), the draft can't be submitted until it is carried
onto the new one: a three-way merge of base, draft ("mine") and the new
published version ("theirs").

The merge works field by field, and item by item inside a list that has the
same length in all three (a step reworded on both sides is one conflict, not
the whole method). Where both sides changed the same thing differently, the
draft's value is kept and the place is reported, so the editor can show the
published wording beside it. Nothing is decided silently: the carried draft
is checked and reviewed against the new published version like any other.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

_MISSING: Any = object()


@dataclass(slots=True)
class Carried:
    document: dict[str, Any]
    # Places as "name" or "steps.5" (lists count from 1), in document order.
    mine: list[str] = field(default_factory=list)  # the draft's edits, carried
    theirs: list[str] = field(default_factory=list)  # the new version's, kept
    both: list[str] = field(default_factory=list)  # both changed: draft's kept


def carry(
    base: Mapping[str, Any], mine: Mapping[str, Any], theirs: Mapping[str, Any]
) -> Carried:
    result = Carried({})
    keys = list(theirs) + [k for k in mine if k not in theirs]
    keys += [k for k in base if k not in theirs and k not in mine]
    for key in keys:
        b, m, t = (
            base.get(key, _MISSING),
            mine.get(key, _MISSING),
            theirs.get(key, _MISSING),
        )
        if _same_length_lists(b, m, t):
            items = [
                _pick(b[i], m[i], t[i], f"{key}.{i + 1}", result) for i in range(len(b))
            ]
            result.document[key] = items
            continue
        value = _pick(b, m, t, key, result)
        if value is not _MISSING:
            result.document[key] = value
    return result


def _pick(b: Any, m: Any, t: Any, place: str, result: Carried) -> Any:
    if m == t:
        return m
    if m == b:
        result.theirs.append(place)
        return t
    if t == b:
        result.mine.append(place)
        return m
    result.both.append(place)
    return m


def _same_length_lists(*values: Any) -> bool:
    return (
        all(isinstance(v, Sequence) and not isinstance(v, str) for v in values)
        and len({len(v) for v in values}) == 1
    )
