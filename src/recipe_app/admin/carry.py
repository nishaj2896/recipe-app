"""Carry a draft's edits onto a newer published version (ADR-0028 rule 3).

A draft is written on top of the version that was published when it was
started (its base). If another version is published meanwhile (during the
parallel run, from Git), the draft can't be submitted until it is carried
onto the new one: a three-way merge of base, draft ("mine") and the new
published version ("theirs").

Fields merge one by one. Lists merge like diff3: each side's list is aligned
with the base (steps by their text, ingredients by their id), and each side's
runs of inserted, removed or changed items are applied where they don't
overlap. An ingredient both sides kept merges field by field, so a published
amount fix survives a draft that only added another ingredient.

Where both sides changed the same place differently, the draft's value is
kept and the place is reported with the published value beside it
(`conflicts`), so the editor can show it and a person must look at it before
the draft is submitted. Nothing is decided silently.
"""

import json
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

_MISSING: Any = object()


@dataclass(slots=True)
class Carried:
    document: dict[str, Any]
    # Places as "name" or "steps.5" (lists count from 1, in the carried
    # draft), in document order.
    mine: list[str] = field(default_factory=list)  # the draft's edits, carried
    theirs: list[str] = field(default_factory=list)  # the new version's, kept
    both: list[str] = field(default_factory=list)  # both changed: draft's kept
    # One entry per conflict: the places it covers in the carried draft and
    # what the published version has there instead (a field's value, or the
    # list items it has in place of the draft's; None where it has nothing).
    conflicts: list[dict[str, Any]] = field(default_factory=list)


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
        if _all_lists(b, m, t) and not (m in (t, b) or t == b):
            result.document[key] = _merge_list(key, b, m, t, result)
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
    _conflict(result, [place], None if t is _MISSING else t)
    return m


def _conflict(result: Carried, places: list[str], published: Any) -> None:
    result.both.extend(places)
    result.conflicts.append({"places": places, "published": published})


@dataclass(slots=True)
class _Hunk:
    side: str  # "mine" or "theirs"
    start: int  # base[start:end] is replaced by items
    end: int
    items: list[Any]


def _merge_list(
    key: str, base: list[Any], mine: list[Any], theirs: list[Any], result: Carried
) -> list[Any]:
    """diff3 over lists aligned by item identity (see the module notes)."""
    same_mine, hunks_mine = _align(base, mine, "mine")
    same_theirs, hunks_theirs = _align(base, theirs, "theirs")
    out: list[Any] = []

    def places(count: int) -> list[str]:
        first = len(out) + 1
        # A removal has no item left: name the place where it was.
        return [f"{key}.{first + i}" for i in range(max(count, 1))]

    def stable(index: int) -> None:
        b, m, t = base[index], same_mine[index], same_theirs[index]
        place = f"{key}.{len(out) + 1}"
        if m in (t, b):
            if m != t:
                result.theirs.append(place)
            out.append(t)
        elif t == b:
            result.mine.append(place)
            out.append(m)
        elif all(isinstance(v, Mapping) for v in (b, m, t)):
            # The same ingredient changed on both sides: merge its fields.
            merged = carry(b, m, t)
            if merged.both:
                _conflict(result, [place], t)
            elif merged.mine and not merged.theirs:
                result.mine.append(place)
            elif merged.theirs and not merged.mine:
                result.theirs.append(place)
            else:
                result.mine.append(place)
                result.theirs.append(place)
            out.append(merged.document)
        else:
            _conflict(result, [place], [t])
            out.append(m)

    position = 0
    for start, end, members in _groups(hunks_mine + hunks_theirs):
        for index in range(position, start):
            stable(index)
        m = _content(base, same_mine, members, "mine", start, end)
        t = _content(base, same_theirs, members, "theirs", start, end)
        b = base[start:end]
        if m in (t, b):
            if m != t:
                result.theirs.extend(places(len(t)))
            out.extend(t)
        elif t == b:
            result.mine.extend(places(len(m)))
            out.extend(m)
        else:
            _conflict(result, places(len(m)), t)
            out.extend(m)
        position = end
    for index in range(position, len(base)):
        stable(index)
    return out


def _align(
    base: list[Any], other: list[Any], side: str
) -> tuple[dict[int, Any], list[_Hunk]]:
    """Which base items the other list kept (base index -> its item) and
    the runs it inserted, removed or replaced."""
    matcher = SequenceMatcher(
        None,
        [_identity(v) for v in base],
        [_identity(v) for v in other],
        autojunk=False,
    )
    same: dict[int, Any] = {}
    hunks = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                same[i1 + offset] = other[j1 + offset]
        else:
            hunks.append(_Hunk(side, i1, i2, list(other[j1:j2])))
    return same, hunks


def _groups(hunks: list[_Hunk]) -> list[tuple[int, int, list[_Hunk]]]:
    """Hunks of both sides that touch the same base items, merged into one
    range. Two insertions at the same place, or an insertion where the other
    side's change starts, are one group (their order is unknown); a change
    that ends where the other side inserts is not."""
    groups: list[tuple[int, int, list[_Hunk]]] = []
    for hunk in sorted(hunks, key=lambda h: (h.start, h.end)):
        if groups:
            start, end, members = groups[-1]
            if hunk.start < end or hunk.start == start:
                groups[-1] = (start, max(end, hunk.end), [*members, hunk])
                continue
        groups.append((hunk.start, hunk.end, [hunk]))
    return groups


def _content(
    base: list[Any],
    same: Mapping[int, Any],
    members: list[_Hunk],
    side: str,
    start: int,
    end: int,
) -> list[Any]:
    """What one side has in place of base[start:end]."""
    own = sorted((h for h in members if h.side == side), key=lambda h: (h.start, h.end))
    items: list[Any] = []
    index = start
    for hunk in own:
        items.extend(same[i] for i in range(index, hunk.start))
        items.extend(hunk.items)
        index = hunk.end
    items.extend(same[i] for i in range(index, end))
    return items


def _identity(value: Any) -> Hashable:
    if isinstance(value, Mapping) and isinstance(value.get("id"), str):
        return ("id", value["id"])
    if isinstance(value, Hashable):
        return ("value", value)
    return ("json", json.dumps(value, sort_keys=True, default=str))


def _all_lists(*values: Any) -> bool:
    return all(isinstance(v, Sequence) and not isinstance(v, str) for v in values)
