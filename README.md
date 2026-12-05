# Pantry-to-Plate

Tell it what's in your kitchen, and it shows you what you can cook.

Pantry-to-Plate is a recipe recommendation API. You pick the ingredients you have from a catalog. The API returns a deck of recipe cards, ranked by how much of each recipe you can already make. Household staples like salt, oil and spices are assumed, so you never have to tick them.

> **Status: early development.** The `v1` API runs on an in-memory seed of hand-picked recipes. A database comes next. See [Roadmap](#roadmap).

## How it works

1. **Pick, don't type.** The app downloads the ingredient catalog and you tick what you have. Requests carry stable ingredient ids, never free text, so there are no spelling or plural mismatches ([ADR-0001](docs/adr/0001-ingredient-normalization.md)).
2. **Staples are assumed.** Every ingredient has a class: core, supporting, aromatic or staple. Staples count as available unless you say you're out of one ([ADR-0002](docs/adr/0002-household-staples.md)).
3. **Recipes are ranked by a weighted, size-aware score.** A nearly complete curry ranks above a one-ingredient dish you can fully make, and a missing main ingredient costs more than a missing spice. Ties are broken by total cooking time, then by recipe id, so the same request always gives the same order ([ADR-0003](docs/adr/0003-weighted-match-scoring.md)).
4. **Swipe through decks.** Results come in decks of up to 20 cards and are paged with a signed cursor. You can filter by diet (vegan, vegetarian, egg, non-veg) and by maximum total time.

## Tech stack

| | |
|---|---|
| Language | Python 3.12 |
| Web framework | FastAPI, Pydantic v2, Uvicorn |
| Packaging | [uv](https://docs.astral.sh/uv/), with a committed `uv.lock` |
| Quality | Ruff (lint and format), mypy (strict), pytest, pre-commit |
| Web app | React 19, TypeScript (strict), Vite, Vitest, ESLint, Prettier, Node 22 ([ADR-0006](docs/adr/0006-frontend-web-app.md)) |

## Getting started

**Prerequisites:** [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs the pinned Python version for you.

```bash
git clone https://github.com/nishaj2896/recipe-app.git
cd recipe-app
uv sync --locked             # create .venv and install exactly what uv.lock pins; fails if the lock is stale
uv run pre-commit install    # run the checks on every commit
uv run pytest                # should pass
```

## Running the whole app

There are two ways to run everything with one command. Both serve the web app on <http://localhost:5173> and the API on <http://127.0.0.1:8000>, so run one at a time.

**In Docker** (needs only [Docker Desktop](https://www.docker.com/products/docker-desktop/), running):

```bash
docker compose up --build    # Ctrl+C stops it; `docker compose down` removes the containers and keeps the data
```

It starts the database, applies the migrations and loads the data files (the one-off `migrate` and `sync` services, in that order), then starts the API and the Vite dev server. Web changes reload live. After changing Python code, data files or migrations, run it again with `--build`; `RECIPE_APP_GIT_SHA=$(git rev-parse HEAD) docker compose up --build` also stamps the image with the commit, for the dashboard's Commit column.

The API image is distroless and under the 150 MB limit of ADR-0015. It runs as uid 65532 with a read-only filesystem, and it has no shell, so `docker compose exec api sh` doesn't work. Its program is `recipe-app`, so `docker compose run --rm api db sync` runs a command in it. To look inside the running API, attach a throwaway container as the same user: `docker run --rm -it --user 65532:65532 --pid container:recipe-app-api-1 --network container:recipe-app-api-1 busybox`, then `ls /proc/1/root/app` (`docker compose ps` shows the container's name, if it isn't `recipe-app-api-1`).

**On your machine** (needs Docker Desktop for the database, plus uv and Node 22):

```bash
scripts/dev.sh               # add --host to open it from a phone on the same Wi-Fi
```

It does the same steps with your local tools, so the API runs from your checkout. Ctrl+C stops both servers; `docker compose down` stops the database. On its first run it writes a git-ignored `.env` from [`.env.example`](.env.example) with a new signing key, and other commands can read it too: `uv run --env-file .env recipe-app db sync`. The sections below do the same steps by hand.

## Watching it: dashboard and traces

```bash
scripts/observe.sh           # the Docker app plus Prometheus, Grafana and Jaeger
python3 scripts/traffic.py   # in another window: a steady mix of requests, Ctrl+C stops it
```

`scripts/observe.sh` runs `docker compose --profile observability up` with the API sending traces to Jaeger (ADR-0014 rule 10), then prints the links:

| What | Where |
|---|---|
| Dashboard (Grafana, no login) | <http://localhost:3000>: rate, errors and latency by route, 503s by cause, requests in flight, the database pool, the catalog per pod |
| Traces (Jaeger) | <http://localhost:16686>, service `recipe-app-api` |
| Prometheus | <http://localhost:9090> |

To follow one request: take its `X-Request-ID` (the traffic script prints the last search's), search Jaeger for the tag `request_id=<id>`, and the trace shows the request with each SQL statement under it. Its log line carries the same `trace_id`. The dashboard is [`observability/grafana/dashboards/recipe-app.json`](observability/grafana/dashboards/recipe-app.json): edits in Grafana aren't saved, so change the file.

**The outage drill.** With traffic running, `docker compose kill postgres`. Within seconds the 503 panel rises with cause `connect`, while `curl -s localhost:8000/readyz` still answers 200: a database outage doesn't pull the pod out of the load balancer (ADR-0014 rule 1). `docker compose start postgres` brings it back, and the 503s stop on their own. `docker compose --profile observability down` stops everything.

## Running the API

The API reads recipes and the ingredient catalog from PostgreSQL, so start the local database, create the tables and load the data files first:

```bash
docker compose up -d --wait postgres
export DATABASE_URL=postgresql+asyncpg://recipe_app:recipe_app@localhost:5433/recipe_app
uv run recipe-app db migrate
uv run recipe-app db sync
```

It also signs its "generate more" cursors, so it needs a signing key before it starts. For local use, make a throwaway one:

```bash
export CURSOR_ACTIVE_KID=dev
export CURSOR_SIGNING_KEYS="{\"dev\": \"$(uv run python -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')\"}"
export API_DOCS=true         # serve /docs; off unless set
uv run recipe-app serve      # or: uv run uvicorn --factory recipe_app.api.app:build_app --reload
```

Then open <http://127.0.0.1:8000/docs> and try `POST /api/v1/recipes/search` with `{"ingredient_ids": ["potato", "peas"]}`.

| Variable | Meaning |
|---|---|
| `CURSOR_SIGNING_KEYS` | JSON object of key id to a base64url key of at least 32 bytes. Every key verifies cursors |
| `CURSOR_ACTIVE_KID` | The key id that signs new cursors |
| `DATABASE_URL` | `postgresql+asyncpg://` URL of the database the sync filled |
| `API_DOCS` | `true` serves `/docs`, `/redoc` and `/openapi.json`; unset or `false` (production) answers them with 404. `scripts/dev.sh` and `docker compose` turn it on |
| `LOG_LEVEL` | `DEBUG`, `INFO` (default), `WARNING` or `ERROR` |
| `LOG_FORMAT` | `json` (default): one JSON object per line on stdout. `text`: readable lines; `scripts/dev.sh` uses it |
| `DATABASE_CONNECT_TIMEOUT_SECONDS` | Opening a connection (default 3) |
| `DATABASE_POOL_TIMEOUT_SECONDS` | Waiting for a free pooled connection (default 2) |
| `DATABASE_STATEMENT_TIMEOUT_SECONDS` | One SQL statement, set by Postgres per transaction; the driver gives up a second later (default 3) |
| `DATABASE_POOL_SIZE`, `DATABASE_POOL_MAX_OVERFLOW` | Connections per process: 5 kept, 5 more under load (defaults). Pods × their sum must stay under Postgres's `max_connections` |
| `RETRY_AFTER_SECONDS` | The `Retry-After` on a 503 (default 2) |
| `REQUEST_TIMEOUT_SECONDS` | The whole request; past it the client gets a 503 (default 8) |
| `MAX_IN_FLIGHT_REQUESTS` | Requests running at once per process; one more gets a 503 at once (default 64) |
| `METRICS_PORT` | Port of `/metrics`, for Prometheus only; never routed by the ingress (default 9000; must differ from `API_PORT`) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Base URL of an OTLP/HTTP collector, such as `http://jaeger:4318`; the app posts to `/v1/traces` under it. Unset (default): tracing is off and costs nothing (ADR-0014 rule 8) |
| `OTEL_SERVICE_NAME` | The service name on every span (default `recipe-app-api`) |
| `OTEL_TRACES_SAMPLER_ARG` | Share of new traces kept, 0 to 1 (default 1.0). `OTEL_TRACES_SAMPLER` may only be unset or `parentbased_traceidratio` |
| `TRACE_TRUST_INCOMING` | `true` continues a client's `traceparent`; `false` (default) starts a new trace for every request. Turn on only behind an ingress that strips outside trace headers (ADR-0014 rule 6) |
| Other `OTEL_*` | Passed through to the exporter unchecked: `OTEL_EXPORTER_OTLP_HEADERS` (for a collector that needs a token), `OTEL_EXPORTER_OTLP_CERTIFICATE`, `OTEL_EXPORTER_OTLP_COMPRESSION`, `OTEL_RESOURCE_ATTRIBUTES`. While the collector is down, the exporter logs a WARNING about every 5 s and requests are unaffected |
| `READINESS_DRAIN_SECONDS` | After the first SIGTERM, how long the app keeps serving while `/readyz` answers 503, before the drain starts (whole seconds, default 5; 0 skips it). A second SIGTERM skips it |
| `SHUTDOWN_GRACE_SECONDS` | After that, how long in-flight requests may finish (whole seconds, default 20). With the 5 s above, 25 s: under Kubernetes's 30 s |
| `KEEP_ALIVE_TIMEOUT_SECONDS` | Idle keep-alive connections close after this; keep it above the load balancer's idle timeout (whole seconds, default 75) |
| `API_HOST`, `API_PORT` | Where `recipe-app serve` listens (defaults `127.0.0.1`, `8000`; the image sets `0.0.0.0`) |
| `RECIPE_APP_MEDIA_URL` | Origin the dish photos are served from, such as `https://images.stovekin.app`: https, no path or trailing slash (`http://localhost` allowed for a local stand-in). Photo URLs become `<origin>/dishes/<recipe id>/<version>/<width>.webp`. Unset (default): `https://images.stovekin.app`, for local development too; tests use a local stand-in (ADR-0021 rules 5 and 11) |
| `RECIPE_APP_ENVIRONMENT` | Unset (default) for local development, or exactly `production`. Any other value refuses to start, so a typo can't turn the origin lock off. In production, `ORIGIN_AUTH_KEYS` is required (ADR-0024 rule 2a) |
| `ORIGIN_AUTH_KEYS` | The origin lock's keys: one, or two while one is rotated out, comma-separated, each at least 32 characters of `A-Z a-z 0-9 _ -`. When set, every request except `/healthz` and `/readyz` needs `X-Origin-Auth` to match one, or it gets 403. Only the Cloudflare Worker holds a key. Unset (default): the lock is off, which is allowed only outside production (ADR-0024 rule 2a) |
| `RECIPE_APP_DATA_DIR` | Folder with `ingredients.v1.toml` and the `recipes/` folder of `*.toml` files (default `./data`); only `recipe-app db sync` reads it |

The app refuses to start if a key is missing or too short, if `API_DOCS` is anything but `true` or `false`, if `DATABASE_URL` is missing, or if the database has never been synced. A bad setting stops it with one message that names every variable at fault, never their values. Its first log line lists the settings it started with, the password and keys hidden (ADR-0013 rule 8). It loads the catalog once at startup, so after a sync, restart the app to pick up the new catalog. In production the keys come from the secret store, never from the repo or the logs.

Every response carries an `X-Request-ID` header. A valid incoming one (8 to 64 letters, digits, `-` or `_`) is kept, so a proxy can set it; otherwise the app makes a new one. Every log line written during a request carries the same `request_id`, and so does the body of every 5xx error, so the ID from an error screen finds its log lines. Each request writes one access line with its method, route template (never the raw path or query), status and duration (ADR-0013 rules 4 and 5). With tracing on, log lines written during a sampled request also carry `trace_id` and `span_id`, so a log line leads to its trace (ADR-0014 rule 5).

When the database is down, too slow, or out of connections, the API answers `503` with the problem type `/problems/service-unavailable` and `Retry-After`, and logs one WARNING naming the cause (`statement timeout`, `pool timeout`, `connection lost (57P01)`, `query cancelled (57014)` when someone cancelled it by hand, ...). `/api/v1/ingredients` and `/api/v1/staples` keep answering from memory. Any other error is still a `500` (ADR-0013 rule 1).

In the app, the swipe deck answers a `503` with "Our kitchen is busy right now" and keeps its "Try again" button disabled for the `Retry-After` seconds, counting down. Every open deck retrying at once would only keep a recovering database busy. No other screen retries a `503` by itself either: it shows its error and its own Try again at once, while a dropped connection or another error is still retried up to three times.

**Break it on purpose.** `tests/chaos` does this in CI through a proxy that cuts, freezes or refuses the database link. To see it by hand, with `docker compose up --build` running, in a second terminal:

```bash
curl -si 'http://127.0.0.1:8000/api/v1/recipes?q=paneer' | head -1   # 200
docker compose kill postgres
curl -si 'http://127.0.0.1:8000/api/v1/recipes?q=paneer'             # 503 at once, with Retry-After and a request_id
curl -si 'http://127.0.0.1:8000/api/v1/ingredients' | head -1        # still 200: served from memory
docker compose logs api | grep 'database unavailable'                  # one WARNING per failed request, naming the cause
docker compose start postgres
curl -si 'http://127.0.0.1:8000/api/v1/recipes?q=paneer' | head -1   # 200 again once it is up: no API restart
```

Open the deck at <http://localhost:5173> while the database is down to see its message. Expect no stack trace in any response and no request that hangs: the 503 comes within the request deadline (8 s), usually at once.

| Endpoint | What it does |
|---|---|
| `POST /api/v1/recipes/search` | One swipe deck for a pantry, with filters and a `next_cursor` |
| `GET /api/v1/recipes/{id}` | One recipe |
| `GET /api/v1/ingredients` | The ingredient catalog for the picker (ETag, `304` when unchanged) |
| `GET /api/v1/staples` | Staples grouped by kind and category (ETag, `304` when unchanged) |
| `GET /healthz` | Liveness: the process answers. Never asks the database |
| `GET :9000/metrics` | Prometheus metrics, on `METRICS_PORT`, not the API port (ADR-0014 rules 3 and 4) |
| `GET /readyz` | Readiness: 200 `{"status": "ready"}`, or 503 `/problems/not-ready` once shutdown has begun. Never asks the database, so a database outage doesn't take every instance out of the load balancer (ADR-0014 rule 1) |

Every error is an [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) `application/problem+json` body. A stale cursor returns `422` with type `/problems/cursor-expired`: search again without a cursor. A search whose only problem is ingredient ids the server's catalog doesn't know returns `422` with type `/problems/unknown-ingredient` and the same `errors` list: right after a catalog update a pod may lag behind the app, so try again in a minute (ADR-0014 rule 9).

## Development

| Task | Command |
|---|---|
| Run the tests | `uv run pytest` |
| Run only the API contract (the Task 1 gate) | `uv run pytest tests/contract -v` |
| Run only the query-plan checks on 50,000 recipes (the Task 2 gate) | `uv run pytest tests/gate -v` (needs `TEST_DATABASE_URL`) |
| Print the search's query plans to read them | `uv run python -m tests.gate load`, then `uv run python -m tests.gate explain` (needs `DATABASE_URL` of an empty, migrated throwaway database) |
| Time the search on 50,000 recipes: p50, p95 and p99 per search (the Task 3 gate) | `uv run python -m tests.gate load`, then `uv run python -m tests.gate bench` (same database as above; `--rounds 5` for a quick look, `--check` to fail above twice the budget as CI does) |
| Lint | `uv run ruff check` |
| Format | `uv run ruff format` |
| Type check | `uv run mypy` |
| Run every pre-commit check | `uv run pre-commit run --all-files` |
| Add a dependency | `uv add <package>` (or `uv add --dev <package>`) |
| Start the local database | `docker compose up -d --wait postgres` |
| Stop it (keeps the data) | `docker compose down` |
| Wipe it | `docker compose down -v` |
| Apply migrations | `uv run recipe-app db migrate` (needs `DATABASE_URL`; does what `uv run alembic upgrade head` does; compose and the image use it, since the image has no shell (ADR-0015 rule 6)) |
| Publish dish photos to R2 (ADR-0021) | `uv run python scripts/photos.py build <folder> --out <dir>`, then `upload <dir> --account-id <id>` (reads the key from the macOS Keychain; `--dry-run` uploads nothing), then `apply <dir>`. `check` asks the photo host for every photo, as the nightly job does |
| Check the API image as CI does: size under 150 MB, Trivy, a read-only smoke test | `scripts/image-build.sh && scripts/image-check.sh` (needs Docker; ADR-0015 rules 1, 3, 4, 5 and 7) |
| Load the data files into the database | `uv run recipe-app db sync` (needs `DATABASE_URL`) |
| New migration (a draft: read it before committing) | `uv run alembic revision --autogenerate -m "<what changed>"` |
| Run the database tests | `TEST_DATABASE_URL=postgresql+asyncpg://recipe_app:recipe_app@localhost:5433/recipe_app uv run pytest` |

Point the app at it with `DATABASE_URL=postgresql+asyncpg://recipe_app:recipe_app@localhost:5433/recipe_app`.

Tool settings live in `pyproject.toml`. mypy runs in strict mode, and pytest treats warnings as errors.

### Web app

The web app lives in `web/`. Run these from that folder, after `npm ci`:

| Task | Command |
|---|---|
| Start it (proxies `/api` to the API on `:8000`; set `API_URL` to change) | `npm run dev` |
| Run the tests | `npm test` |
| Lint, type check, check formatting | `npm run lint`, `npm run typecheck`, `npm run format:check` |
| Regenerate the API types after changing the API | `npm run api:generate` (commit `openapi.json` and `src/api/schema.d.ts`) |
| Build for production | `npm run build` |
| Install the browser the end-to-end tests use (once) | `npx playwright install --with-deps chromium` |
| Run the end-to-end, accessibility and motion tests (the frontend gate) | `npm run e2e` (needs `DATABASE_URL` of a migrated, synced database; starts the API and the built app itself) |

## Project layout

```text
src/recipe_app/
├── domain/      # pure business rules: normalization, staples, scoring. No I/O, no framework.
├── services/    # use cases that combine the domain with data access
├── infra/       # adapters: data files, and later the database
└── api/         # FastAPI routers and request/response schemas
tests/           # mirrors src/; tests/contract drives the API end to end over HTTP,
                 # tests/gate checks and times the search on 50,000 recipes
docs/adr/        # architecture decision records
observability/   # local Prometheus config, Grafana data sources and the dashboard JSON
web/             # the web app (React); src/api/schema.d.ts is generated from web/openapi.json
```

Dependencies point inward: `api` → `services` → `domain`, with `infra` plugged in behind interfaces. The domain never imports FastAPI or a database driver, so the core rules can be tested without HTTP, and swapping storage later doesn't touch them.

## Architecture decisions

Decisions that would be expensive to reverse are recorded as ADRs in [`docs/adr/`](docs/adr/):

- [ADR-0001](docs/adr/0001-ingredient-normalization.md): users pick ingredients from a catalog by id, and normalization applies only to catalog data and search
- [ADR-0002](docs/adr/0002-household-staples.md): ingredient classes and household staples are server-owned catalog data
- [ADR-0003](docs/adr/0003-weighted-match-scoring.md): recipes are ranked by a weighted, size-aware score with a deterministic integer sort key
- [ADR-0004](docs/adr/0004-coconut-category-rule.md): coconut products are filed by what they are used as
- [ADR-0005](docs/adr/0005-postgres-persistence.md): recipes and the catalog live in PostgreSQL, loaded from the reviewed data files
- [ADR-0006](docs/adr/0006-frontend-web-app.md): the frontend is a mobile-first web app in `web/`, on the same origin as the API
- [ADR-0007](docs/adr/0007-ranking-in-postgres.md): Postgres ranks and pages the search, using scores Python computed
- [ADR-0008](docs/adr/0008-recipe-content-and-photos.md): recipes carry quantities, steps and a photo, written for this project
- [ADR-0009](docs/adr/0009-plan-ahead-label.md): recipes that need a long wait say "Plan ahead"
- [ADR-0010](docs/adr/0010-photos-on-the-swipe-cards.md): the swipe card shows the dish photo
- [ADR-0011](docs/adr/0011-dish-photos-stay-in-git.md): dish photos stay in Git (no LFS or object storage yet); superseded by ADR-0021
- [ADR-0012](docs/adr/0012-search-food-rules-and-mood.md): recipe search, food rules (diet, Jain, allergies), the mood screen and "Pairs well with"
- [ADR-0013](docs/adr/0013-production-hardening.md): production hardening: 503s when the database fails, time budgets, JSON logs, request IDs, graceful shutdown and the chaos test
- [ADR-0014](docs/adr/0014-observability.md): observability: `/healthz` vs `/readyz`, Prometheus metrics, OpenTelemetry traces and the local dashboard
- [ADR-0015](docs/adr/0015-container-image.md): the container image: distroless base with Python 3.12, size and CVE gates in CI, read-only and non-root, no shell
- [ADR-0016](docs/adr/0016-cook-mode-backup-and-active-time.md): Cook Mode, copying missing items, backup export and import (the fix for #55), active vs total time, one-pot filter and reviewed swaps
- [ADR-0018](docs/adr/0018-hands-free-cook-mode-use-it-up-and-optional-ingredients.md): hands-free Cook Mode (voice, read-aloud, named timers), use-it-up stars that lead the deck, and optional ingredients on the card
- [ADR-0019](docs/adr/0019-saved-recipes-in-one-request.md): saved recipes in one request (`GET /api/v1/recipes/cards`) for the cookbook
- [ADR-0020](docs/adr/0020-recipe-nutrition-per-serving.md): recipe nutrition per serving, computed from the main ingredients
- [ADR-0021](docs/adr/0021-dish-photos-on-cloudflare-r2.md): dish photos move to Cloudflare R2 behind `images.stovekin.app`, in 400, 800 and 1200 px sizes with names that never change
- [ADR-0022](docs/adr/0022-backup-and-disaster-recovery.md): dish photos, originals and recorded voice are copied every night to a locked Backblaze B2 bucket in a separate account; copy never sync, read-only R2 key, monthly Git bundles
- [ADR-0024](docs/adr/0024-api-hosting-cloud-run-and-neon.md): the API runs on Cloud Run with a Neon Postgres database, both in Singapore, behind `api.stovekin.app` (a Cloudflare Worker); keyless deploys from `main`, a read-only database role for the API

To change one of these decisions, add a new ADR that supersedes it rather than rewriting the old one.

## Roadmap

- [x] Project foundation: uv, Ruff, mypy strict, pytest, pre-commit
- [x] Design decisions (ADR-0001 to ADR-0003)
- [x] Ingredient normalization
- [x] Ingredient catalog and staples as data
- [x] Domain entities: ingredients, recipes, computed diet
- [x] Matching and ranking engine
- [x] Deck assembly and signed cursor
- [x] Repository interface with an in-memory seed
- [x] Service layer
- [x] HTTP API (`/api/v1`) with RFC 9457 errors
- [x] Contract tests for the Task 1 verification gate
- [x] PostgreSQL persistence, checked on 50,000 recipes (the Task 2 gate)
- [x] Ranking in PostgreSQL, every search within p95 200 ms on 50,000 recipes, checked in CI (the Task 3 gate)

Later: Docker, Kubernetes.

## Contributing

- Create one branch per change from an up-to-date `main`.
- Write commit messages as [Conventional Commits](https://www.conventionalcommits.org/), for example `feat(domain): add ingredient normalization`.
- Open a pull request. The pre-commit checks and the tests must pass.
- PRs are squash-merged, so `main` gets one clean commit per change.
