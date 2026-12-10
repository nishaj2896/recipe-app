"""The three-way merge that carries a draft onto a newer published version."""

from typing import Any

from recipe_app.admin.carry import carry

BASE: dict[str, Any] = {
    "name": "Carrot Poriyal",
    "serves": 4,
    "cook_minutes": 10,
    "steps": ["Grate.", "Fry the seeds.", "Add dal.", "Add chillies.", "Cook 5 m."],
    "moods": ["savoury"],
}


def test_each_side_keeps_its_own_edits() -> None:
    mine = {
        **BASE,
        "cook_minutes": 12,
        "steps": [*BASE["steps"][:3], "Add chilli.", "Cook 5 m."],
    }
    theirs = {**BASE, "serves": 3, "steps": ["Grate finely.", *BASE["steps"][1:]]}

    carried = carry(BASE, mine, theirs)

    assert carried.document == {
        **BASE,
        "serves": 3,
        "cook_minutes": 12,
        "steps": [
            "Grate finely.",
            "Fry the seeds.",
            "Add dal.",
            "Add chilli.",
            "Cook 5 m.",
        ],
    }
    assert carried.mine == ["cook_minutes", "steps.4"]
    assert carried.theirs == ["serves", "steps.1"]
    assert carried.both == []


def test_both_changed_keeps_the_draft_and_says_where() -> None:
    mine = {**BASE, "steps": [*BASE["steps"][:4], "Cook 6 to 7 m."]}
    theirs = {**BASE, "steps": [*BASE["steps"][:4], "Cover and cook 5 m."]}

    carried = carry(BASE, mine, theirs)

    assert carried.document["steps"][4] == "Cook 6 to 7 m."
    assert carried.both == ["steps.5"]


def test_the_same_edit_on_both_sides_is_no_conflict() -> None:
    mine = {**BASE, "serves": 2}

    carried = carry(BASE, mine, dict(mine))

    assert carried.document == mine
    assert (carried.mine, carried.theirs, carried.both) == ([], [], [])


def test_lists_of_different_lengths_merge_as_a_whole() -> None:
    mine = {**BASE, "steps": [*BASE["steps"], "Serve."]}
    theirs = {**BASE, "steps": BASE["steps"][:4]}

    carried = carry(BASE, mine, theirs)

    assert carried.document["steps"] == mine["steps"]
    assert carried.both == ["steps"]


def test_added_and_removed_fields() -> None:
    mine = {**BASE, "plan_ahead": {"wait_minutes": 60, "note": "soak"}}
    theirs = {k: v for k, v in BASE.items() if k != "moods"}

    carried = carry(BASE, mine, theirs)

    assert "moods" not in carried.document
    assert carried.document["plan_ahead"] == {"wait_minutes": 60, "note": "soak"}
    assert carried.mine == ["plan_ahead"]
    assert carried.theirs == ["moods"]
    # The published version's field order wins; the draft's new fields follow.
    assert list(carried.document) == [*theirs, "plan_ahead"]
