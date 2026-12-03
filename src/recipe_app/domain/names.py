"""How a recipe's name is written (ADR-0008 rule 9).

Names are stored the way the apps show them, in title case: each word starts
with a capital, and so does each part of a hyphenated word ("Stir-Fry").
Short joining words stay lower case unless they open the name or a bracket:
English ones ("Macaroni and Cheese"), the European ones in dish names
("Pasta Aglio e Olio", "Coq au Vin") and the Hindi and Gujarati "of"
("Gajar ka Halwa", "Lagan nu Custard"). Letters after the first are kept as
written, so "BLT" and "General Tso's Chicken" stay as they are. The apps
don't change a name at display time; the data is the one place it is set.
"""

import re

JOINING_WORDS = frozenset(
    {
        # English
        "a", "an", "and", "as", "at", "by", "for",
        "in", "of", "on", "or", "the", "to", "with",
        # Italian, Spanish, Portuguese and French
        "al", "alla", "alle", "au", "con", "de", "e",
        # Hindi and Gujarati "of"
        "ka", "ke", "ki", "ni", "no", "nu",
    }
)  # fmt: skip

_WORD = re.compile(r"\S+")


def _part(part: str, first: bool) -> str:
    """One hyphen-separated piece: capitalise its first letter, keep the rest."""
    match = re.search(r"[^\W\d_]", part)
    if match is None:
        return part
    at = match.start()
    letters = part[at:].rstrip(")")
    if not first and part[:at] == "" and letters.lower() in JOINING_WORDS:
        return part[:at] + part[at:].lower()
    return part[:at] + part[at].upper() + part[at + 1 :]


def title_case(name: str) -> str:
    """`name` in the stored style. Words already capitalised stay as written."""
    words: list[str] = []
    opens = True
    for word in _WORD.findall(name):
        first = opens or word.startswith("(")
        pieces = word.split("-")
        words.append("-".join(_part(p, first or i > 0) for i, p in enumerate(pieces)))
        opens = False
    return " ".join(words)


def name_problem(name: str) -> str | None:
    """Why `name` isn't in the stored style, or None when it is."""
    expected = title_case(name)
    if name == expected:
        return None
    return f"name {name!r} should be written {expected!r}"
