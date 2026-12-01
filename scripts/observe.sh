#!/usr/bin/env bash
# The app with Prometheus, Grafana and Jaeger (ADR-0014 rule 10): the same
# containers as `docker compose up`, plus the observability profile, with
# the API sending traces to Jaeger.
#
#   scripts/observe.sh            # start everything, then open the links it prints
#   python3 scripts/traffic.py    # in another window, to fill the dashboard
#   docker compose --profile observability down    # stop it all
set -euo pipefail

cd "$(dirname "$0")/.."

# Compose files can't switch a variable by profile, so the endpoint is set
# here; plain `docker compose up` leaves it empty and tracing off.
export RECIPE_APP_COMPOSE_TRACES_ENDPOINT=http://jaeger:4318
# So the dashboard's Commit column names this checkout (ADR-0015 rule 5).
export RECIPE_APP_GIT_SHA="${RECIPE_APP_GIT_SHA:-$(git rev-parse HEAD 2>/dev/null || echo unknown)}"

docker compose --profile observability up --build -d --wait "$@"

cat <<'LINKS'

  Web app     http://localhost:5173
  API         http://127.0.0.1:8000
  Dashboard   http://localhost:3000   (Grafana, no login)
  Traces      http://localhost:16686  (Jaeger, service recipe-app-api)
  Prometheus  http://localhost:9090

Fill the dashboard:  python3 scripts/traffic.py
Stop everything:     docker compose --profile observability down
LINKS
