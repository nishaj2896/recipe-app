"""What changed between two versions of a recipe document, field by field.

Lists are compared item by item: ingredients by position (a reordering shows
as changes, which is what a cook sees), steps by number. The admin's screen
highlights the changed words itself; this only says which fields differ.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

# The order the admin shows fields in, matching the recipe files.
FIELD_ORDER = (
    "name",
    "serves",
    "prep_minutes",
    "cook_minutes",
    "plan_ahead",
    "image",
    "cuisine",
    "courses",
    "moods",
    "weather",
    "also_known_as",
    "pairs_with",
    "ingredients",
    "steps",
)


@dataclass(frozen=True, slots=True)
class FieldChange:
    field: str  # e.g. "cook_minutes", "ingredients[3]", "steps[5]"
    old: Any  # None when the field or item was added
    new: Any  # None when it was removed


def diff_documents(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[FieldChange]:
    order = {name: place for place, name in enumerate(FIELD_ORDER)}
    keys = sorted(old.keys() | new.keys(), key=lambda k: (order.get(k, len(order)), k))
    changes: list[FieldChange] = []
    for key in keys:
        before, after = old.get(key), new.get(key)
        if before == after:
            continue
        if (
            key in ("ingredients", "steps")
            and isinstance(before, list)
            and isinstance(after, list)
        ):
            for index in range(max(len(before), len(after))):
                b = before[index] if index < len(before) else None
                a = after[index] if index < len(after) else None
                if b != a:
                    changes.append(FieldChange(f"{key}[{index}]", b, a))
        else:
            changes.append(FieldChange(key, before, after))
    return changes
