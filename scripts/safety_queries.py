#!/usr/bin/env python3
"""Asks a running API the food-safety questions with known answers (ADR-0026 rule 4).

    uv run python scripts/safety_queries.py --base-url URL [--data DIR]
        [--origin-key-file FILE]
    python3 -I scripts/safety_queries.py --base-url URL --snapshot FILE
        [--origin-key-file FILE]

With `--snapshot` (a file from `safety_diff.py snapshot`) it needs only the
standard library: the deploy job runs it that way, so no project dependency
is installed where the deploy credentials are.

The answers come from the recipe data in this checkout, through the same
snapshot `scripts/safety_diff.py` takes. For each food rule (vegetarian,
vegan, Jain, halal, no onion or garlic, and the main allergens) it deals a
few swipe decks from a broad pantry and checks every card keeps the rule. It
asks recipe search with the same rules and checks the results that say they
fit really do, and the ones after them don't. It checks the API lists every
ingredient the data has. Any wrong answer exits 1, so a deploy never moves
traffic to a revision that shows food to someone who can't eat it.

The origin lock (ADR-0024 rule 2a) needs the Worker's key on a direct call:
pass a file holding it, never the key itself on the command line.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent

# A broad pantry, so each deck draws from most of the book.
PANTRY = [
    "onion",
    "tomato",
    "potato",
    "garlic",
    "ginger",
    "green-chilli",
    "paneer",
    "chicken-thighs",
    "egg",
    "basmati-rice",
    "toor-dal",
    "moong-dal",
    "chickpeas",
    "spinach",
    "cauliflower",
    "carrot",
    "green-peas",
    "capsicum",
    "mushroom",
    "tofu",
    "plain-yogurt",
    "milk",
    "butter",
    "wheat-flour",
    "pasta",
    "bread",
    "lemon",
    "coriander-leaves",
    "coconut",
    "peanuts",
    "cashews",
    "prawns",
    "fish-fillet",
    "lamb",
    "cabbage",
    "brinjal",
]
DECKS_PER_RULE = 3
SEARCH_WORDS = ["paneer", "chicken", "dal", "rice", "cake", "curry"]
PAGE = 20  # recipe search's largest page

Entry = Mapping[str, Any]


@dataclass(frozen=True)
class Rule:
    name: str
    request: Mapping[str, Any]
    keeps: Callable[[Entry], bool]


RULES = [
    Rule(
        "vegetarian",
        {"diet": "vegetarian"},
        lambda r: r["diet"] in ("vegan", "vegetarian"),
    ),
    Rule("vegan", {"diet": "vegan"}, lambda r: r["diet"] == "vegan"),
    Rule("Jain", {"diet": "vegetarian", "jain": True}, lambda r: r["jain"]),
    Rule("halal", {"halal": True}, lambda r: r["halal"]),
    Rule(
        "no onion or garlic", {"no_onion_garlic": True}, lambda r: not r["onion_garlic"]
    ),
    Rule(
        "peanut-free",
        {"avoid_allergens": ["peanuts"]},
        lambda r: "peanuts" not in r["allergens"],
    ),
    Rule(
        "nut-free",
        {"avoid_allergens": ["tree-nuts"]},
        lambda r: "tree-nuts" not in r["allergens"],
    ),
    Rule(
        "dairy-free",
        {"avoid_allergens": ["dairy"]},
        lambda r: "dairy" not in r["allergens"],
    ),
    Rule("gluten-free", {"avoid_allergens": ["gluten"]}, lambda r: r["gluten_free"]),
    Rule(
        "egg-free", {"avoid_allergens": ["egg"]}, lambda r: "egg" not in r["allergens"]
    ),
    Rule(
        "shellfish-free",
        {"avoid_allergens": ["crustaceans", "molluscs"]},
        lambda r: not {"crustaceans", "molluscs"} & set(r["allergens"]),
    ),
]


def _snapshot(data: Path) -> dict[str, Any]:
    spec = importlib.util.spec_from_file_location(
        "safety_diff", HERE / "safety_diff.py"
    )
    if spec is None or spec.loader is None:
        raise SystemExit("cannot load safety_diff.py beside this script")
    module = importlib.util.module_from_spec(spec)
    sys.modules["safety_diff"] = module
    spec.loader.exec_module(module)
    taken: dict[str, Any] = module.snapshot(data)
    return taken


class Api:
    def __init__(self, base_url: str, origin_key: str | None) -> None:
        if urllib.parse.urlsplit(base_url).scheme not in ("http", "https"):
            raise SystemExit(f"--base-url must be http or https: {base_url}")
        self.base = base_url.rstrip("/")
        self.headers = {
            "accept": "application/json",
            "content-type": "application/json",
        }
        if origin_key:
            self.headers["x-origin-auth"] = origin_key
        self.calls = 0

    def _send(self, request: urllib.request.Request) -> Any:
        # Two retries for a cold start; the first answer that isn't a 503 counts.
        for attempt in range(3):
            self.calls += 1
            try:
                # The scheme is checked in __init__.
                with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if error.code != 503 or attempt == 2:
                    detail = error.read(300).decode(errors="replace")
                    raise SystemExit(
                        f"{request.get_method()} {request.full_url}: "
                        f"HTTP {error.code} {detail}"
                    ) from None
            time.sleep(3)
        raise SystemExit("unreachable")

    def get(self, path: str, query: Mapping[str, Any] | None = None) -> Any:
        url = self.base + path
        if query:
            url += "?" + urllib.parse.urlencode(query, doseq=True)
        request = urllib.request.Request(url, headers=self.headers)  # noqa: S310
        return self._send(request)

    def post(self, path: str, body: Mapping[str, Any]) -> Any:
        return self._send(
            urllib.request.Request(  # noqa: S310
                self.base + path,
                data=json.dumps(body).encode(),
                headers=self.headers,
                method="POST",
            )
        )


def check_decks(api: Api, recipes: Mapping[str, Entry], pantry: list[str]) -> list[str]:
    problems = []
    for rule in RULES:
        cursor, seen = None, 0
        for _ in range(DECKS_PER_RULE):
            body = {"ingredient_ids": pantry, **rule.request}
            if cursor:
                body["cursor"] = cursor
            deck = api.post("/api/v1/recipes/search", body)
            for card in deck["results"]:
                seen += 1
                entry = recipes.get(card["id"])
                if entry is None:
                    problems.append(f"{rule.name} deck: unknown recipe {card['id']}")
                elif not rule.keeps(entry):
                    problems.append(f"{rule.name} deck shows {entry['name']}")
            cursor = deck.get("next_cursor")
            if not cursor:
                break
        if seen == 0:
            problems.append(f"{rule.name} deck is empty")
        print(f"deck {rule.name}: {seen} cards checked")
    return problems


def check_search(api: Api, recipes: Mapping[str, Entry]) -> list[str]:
    problems = []
    for rule in RULES:
        query = dict(rule.request)
        checked = 0
        for word, offset in ((w, o) for w in SEARCH_WORDS for o in (0, PAGE)):
            found = api.get(
                "/api/v1/recipes", {"q": word, "limit": PAGE, "offset": offset, **query}
            )
            fit = found["fit_total"]
            for index, result in enumerate(found["results"]):
                position = offset + index
                entry = recipes.get(result["id"])
                if entry is None:
                    problems.append(f"search {word!r}: unknown recipe {result['id']}")
                    continue
                checked += 1
                says_fit = position < fit
                if says_fit != rule.keeps(entry):
                    word_fit = "fits" if says_fit else "does not fit"
                    problems.append(
                        f"search {word!r} {rule.name}: says {entry['name']} {word_fit}"
                    )
        print(f"search {rule.name}: {checked} results checked")
    return problems


def check_catalog(api: Api, ingredients: Mapping[str, Entry]) -> list[str]:
    listed = {i["id"] for i in api.get("/api/v1/ingredients")["ingredients"]}
    expected = {key for key, entry in ingredients.items() if not entry["retired"]}
    missing = sorted(expected - listed)
    print(f"catalog: {len(listed)} ingredients listed, {len(expected)} expected")
    return [f"ingredient missing from the API: {key}" for key in missing[:20]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ask a running API the food-safety questions with known answers."
    )
    parser.add_argument("--base-url", required=True)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--data", type=Path, help="recipe data to snapshot (imports the project)"
    )
    source.add_argument(
        "--snapshot",
        type=Path,
        help="a snapshot written by safety_diff.py; needs only the standard library",
    )
    parser.add_argument("--origin-key-file", type=Path)
    args = parser.parse_args(argv)

    key = args.origin_key_file.read_text().strip() if args.origin_key_file else None
    if args.snapshot is not None:
        taken = json.loads(args.snapshot.read_text())
    else:
        taken = _snapshot(args.data or Path("data"))
    pantry = [i for i in PANTRY if i in taken["ingredients"]]
    api = Api(args.base_url, key)
    problems = [
        *check_catalog(api, taken["ingredients"]),
        *check_decks(api, taken["recipes"], pantry),
        *check_search(api, taken["recipes"]),
    ]
    print(f"{api.calls} requests")
    if problems:
        for problem in problems[:50]:
            print(f"::error::{problem}")
        print(f"{len(problems)} wrong food-safety answers", file=sys.stderr)
        return 1
    print("Every food-safety answer matches the recipe data.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
