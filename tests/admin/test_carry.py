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


def test_an_added_step_keeps_a_published_fix_to_another_step() -> None:
    # The draft adds a step and an ingredient while a fix is published: the
    # published cooked-through cue and salt fix both survive.
    base: dict[str, Any] = {
        "steps": ["Marinate.", "Fry 5 m.", "Serve."],
        "ingredients": [
            {"id": "chicken", "amount": 500, "unit": "g"},
            {"id": "salt", "amount": 5, "unit": "g"},
        ],
    }
    theirs = {
        "steps": ["Marinate.", "Fry 12 to 15 m, until no pink remains.", "Serve."],
        "ingredients": [
            {"id": "chicken", "amount": 500, "unit": "g"},
            {"id": "salt", "amount": 4, "unit": "g"},
        ],
    }
    mine = {
        "steps": ["Marinate.", "Fry 5 m.", "Squeeze lemon.", "Serve."],
        "ingredients": [
            *base["ingredients"],
            {"id": "lemon", "amount": 1, "unit": "whole"},
        ],
    }

    carried = carry(base, mine, theirs)

    assert carried.document == {
        "steps": [
            "Marinate.",
            "Fry 12 to 15 m, until no pink remains.",
            "Squeeze lemon.",
            "Serve.",
        ],
        "ingredients": [
            {"id": "chicken", "amount": 500, "unit": "g"},
            {"id": "salt", "amount": 4, "unit": "g"},
            {"id": "lemon", "amount": 1, "unit": "whole"},
        ],
    }
    assert carried.mine == ["steps.3", "ingredients.3"]
    assert carried.theirs == ["steps.2", "ingredients.2"]
    assert carried.both == []
    assert carried.conflicts == []


def test_removing_a_step_the_published_version_changed_is_a_conflict() -> None:
    mine = {**BASE, "steps": [s for s in BASE["steps"] if s != "Add dal."]}
    theirs = {
        **BASE,
        "steps": [*BASE["steps"][:2], "Add soaked dal.", *BASE["steps"][3:]],
    }

    carried = carry(BASE, mine, theirs)

    assert carried.document["steps"] == mine["steps"]
    assert carried.both == ["steps.3"]
    assert carried.conflicts == [
        {"places": ["steps.3"], "published": ["Add soaked dal."]}
    ]


def test_both_appending_at_the_end_is_a_conflict_that_shows_theirs() -> None:
    mine = {**BASE, "steps": [*BASE["steps"], "Serve."]}
    theirs = {**BASE, "steps": [*BASE["steps"], "Garnish and serve."]}

    carried = carry(BASE, mine, theirs)

    assert carried.document["steps"] == mine["steps"]
    assert carried.conflicts == [
        {"places": ["steps.6"], "published": ["Garnish and serve."]}
    ]


def test_an_ingredient_changed_on_both_sides_merges_by_field() -> None:
    base = {"ingredients": [{"id": "salt", "amount": 5, "unit": "g"}]}
    mine = {"ingredients": [{"id": "salt", "amount": 5, "unit": "tsp"}]}
    theirs = {"ingredients": [{"id": "salt", "amount": 4, "unit": "g"}]}

    carried = carry(base, mine, theirs)

    assert carried.document == {
        "ingredients": [{"id": "salt", "amount": 4, "unit": "tsp"}]
    }
    assert carried.both == []


def test_the_same_ingredient_field_changed_on_both_sides_shows_theirs() -> None:
    base = {"ingredients": [{"id": "salt", "amount": 5, "unit": "g"}]}
    mine = {"ingredients": [{"id": "salt", "amount": 6, "unit": "g"}]}
    theirs = {"ingredients": [{"id": "salt", "amount": 4, "unit": "g"}]}

    carried = carry(base, mine, theirs)

    assert carried.document == mine
    assert carried.conflicts == [
        {
            "places": ["ingredients.1"],
            "published": {"id": "salt", "amount": 4, "unit": "g"},
        }
    ]


def test_removing_an_ingredient_the_published_version_changed_is_a_conflict() -> None:
    base = {"ingredients": [{"id": "salt", "amount": 5, "unit": "g"}, {"id": "oil"}]}
    mine = {"ingredients": [{"id": "oil"}]}
    theirs = {"ingredients": [{"id": "salt", "amount": 4, "unit": "g"}, {"id": "oil"}]}

    carried = carry(base, mine, theirs)

    assert carried.document == mine
    assert carried.conflicts == [
        {
            "places": ["ingredients.1"],
            "published": [{"id": "salt", "amount": 4, "unit": "g"}],
        }
    ]


def test_a_field_conflict_shows_the_published_value() -> None:
    carried = carry(BASE, {**BASE, "serves": 2}, {**BASE, "serves": 3})

    assert carried.document["serves"] == 2
    assert carried.conflicts == [{"places": ["serves"], "published": 3}]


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
