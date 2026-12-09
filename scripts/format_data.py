#!/usr/bin/env python3
"""Writes every data file in its canonical form (ADR-0028, phase 0).

    uv run python scripts/format_data.py            # rewrite in place
    uv run python scripts/format_data.py --check    # list files that differ

Covers the recipe files in data/recipes and the three catalog files. The
canonical form is a fixed key order and one layout, with no comments; the
comment after each recipe's `pairs_with` list is generated from the recipes
it names. Rewriting changes no value: the script refuses to write a file
whose values or their types would parse differently afterwards.
"""

import argparse
import json
import sys
import tomllib
from pathlib import Path

from recipe_app.infra.canonical_toml import format_data_dir

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _typed(text: str) -> str:
    # json.dumps tells 1 from 1.0, which == does not.
    return json.dumps(tomllib.loads(text), sort_keys=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="write nothing")
    parser.add_argument("--dir", type=Path, default=DATA_DIR)
    args = parser.parse_args(argv)
    differ = []
    for name, text in format_data_dir(args.dir).items():
        path = args.dir / name
        current = path.read_text(encoding="utf-8")
        if current == text:
            continue
        differ.append(name)
        if args.check:
            continue
        if _typed(text) != _typed(current):
            print(f"{name}: the canonical form would change a value", file=sys.stderr)
            return 1
        path.write_text(text, encoding="utf-8")
    verb = "not in canonical form" if args.check else "rewritten"
    for name in differ:
        print(f"{verb}: {name}")
    return 1 if args.check and differ else 0


if __name__ == "__main__":
    sys.exit(main())
