#!/usr/bin/env python3
"""Sends a steady mix of requests to a local API, so the dashboard has
something to show (ADR-0014 rule 11's drill). Standard library only.

    python3 scripts/traffic.py                  # until Ctrl+C, ~10 requests/s
    python3 scripts/traffic.py --seconds 60 --rate 20

The mix: deck searches with random pantries (most of the traffic), recipe
pages, the ingredient catalog, name searches, and a few mistakes a real
client makes (an unknown recipe, a malformed id, a bad body), so the 4xx
lines aren't empty. It prints one line every 5 s with counts by status, and
the request ID of the last search, to look up its trace in Jaeger.
"""

# random only picks which test request to send next; nothing here is secret.
# ruff: noqa: S311

import argparse
import collections
import json
import random
import time
import urllib.error
import urllib.request

SEARCH_TERMS = ("paneer", "dal", "rice", "chicken", "soup", "pasta", "egg")


def call(
    base: str, method: str, path: str, body: object = None
) -> tuple[int, str, bytes]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(  # noqa: S310 - main() allows only http(s)
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            return (
                response.status,
                response.headers.get("X-Request-ID", ""),
                response.read(),
            )
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("X-Request-ID", ""), error.read()
    except (urllib.error.URLError, TimeoutError):
        return 0, "", b""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--rate", type=float, default=10, help="requests per second")
    parser.add_argument("--seconds", type=float, default=0, help="0 runs until Ctrl+C")
    args = parser.parse_args()
    if not args.base.startswith(("http://", "https://")):
        raise SystemExit("--base must be an http or https URL")

    status, _, body = call(args.base, "GET", "/api/v1/ingredients")
    if status != 200:
        raise SystemExit(f"GET /api/v1/ingredients answered {status}; is the API up?")
    ingredients = [i["id"] for i in json.loads(body)["ingredients"]]
    recipe_ids: list[str] = []

    counts: collections.Counter[int] = collections.Counter()
    last_search = ""
    started = last_report = time.monotonic()
    try:
        while not args.seconds or time.monotonic() - started < args.seconds:
            roll = random.random()
            if roll < 0.55:
                pantry = random.sample(ingredients, k=random.randint(2, 8))
                status, request_id, body = call(
                    args.base,
                    "POST",
                    "/api/v1/recipes/search",
                    {"ingredient_ids": pantry},
                )
                last_search = request_id or last_search
                found = (
                    [r["id"] for r in json.loads(body)["results"]]
                    if status == 200
                    else []
                )
                if found:
                    recipe_ids[:] = found[:20]
            elif roll < 0.75 and recipe_ids:
                status, _, _ = call(
                    args.base, "GET", f"/api/v1/recipes/{random.choice(recipe_ids)}"
                )
            elif roll < 0.85:
                status, _, _ = call(args.base, "GET", "/api/v1/ingredients")
            elif roll < 0.93:
                status, _, _ = call(
                    args.base, "GET", f"/api/v1/recipes?q={random.choice(SEARCH_TERMS)}"
                )
            elif roll < 0.96:
                status, _, _ = call(
                    args.base,
                    "GET",
                    "/api/v1/recipes/01938e5c-0000-7000-8000-000000000000",
                )
            elif roll < 0.98:
                status, _, _ = call(args.base, "GET", "/api/v1/recipes/not-an-id")
            else:
                status, _, _ = call(
                    args.base, "POST", "/api/v1/recipes/search", {"ingredient_ids": []}
                )
            counts[status] += 1

            now = time.monotonic()
            if now - last_report >= 5:
                line = "  ".join(
                    f"{s or 'no answer'}: {n}" for s, n in sorted(counts.items())
                )
                print(f"{line}   last search request id: {last_search}", flush=True)
                last_report = now
            time.sleep(max(0.0, 1 / args.rate - (time.monotonic() - now)))
    except KeyboardInterrupt:
        pass
    print("total:", dict(sorted(counts.items())))


if __name__ == "__main__":
    main()
