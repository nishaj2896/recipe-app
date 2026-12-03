"""The stored style for recipe names (ADR-0008 rule 9)."""

import pytest

from recipe_app.domain.names import name_problem, title_case


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("BLT", "BLT"),
        ("Macaroni and cheese", "Macaroni and Cheese"),
        ("Pasta aglio e olio", "Pasta Aglio e Olio"),
        ("Coq au vin", "Coq au Vin"),
        ("Gajar ka halwa", "Gajar ka Halwa"),
        ("Lagan nu custard", "Lagan nu Custard"),
        ("General Tso's chicken", "General Tso's Chicken"),
        ("Labneh with za'atar", "Labneh with Za'atar"),
        ("Twice-cooked pork", "Twice-Cooked Pork"),
        ("Garlic prawns (gambas al ajillo)", "Garlic Prawns (Gambas al Ajillo)"),
        ("Fish fry (Kerala style)", "Fish Fry (Kerala Style)"),
        ("Chicken 65", "Chicken 65"),
        ("And so on", "And So on"),
        ("Momos (with chutney)", "Momos (With Chutney)"),
    ],
)
def test_title_case(name: str, expected: str) -> None:
    assert title_case(name) == expected


def test_a_name_in_the_style_has_no_problem() -> None:
    assert name_problem("Macaroni and Cheese") is None


def test_a_name_out_of_the_style_says_how_to_write_it() -> None:
    assert name_problem("Macaroni And cheese") == (
        "name 'Macaroni And cheese' should be written 'Macaroni and Cheese'"
    )
