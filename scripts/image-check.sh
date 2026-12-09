#!/usr/bin/env bash
# The Task 6 gate for a built API image (ADR-0015 rules 1, 3, 4, 7 and 8):
#
#   scripts/image-check.sh [image] [kind]   defaults: recipe-app-api:local, api
#
# kind `admin` checks the recipe admin's image (ADR-0028 rule 4) instead: the
# same size, user and Trivy gates with its own size limit, and a smoke test of
# its own (/healthz answers, an unsigned request is refused, SIGTERM exits 0).
#
#   1. size: the unpacked filesystem must be under 150 MB (rule 1; 175 MB for
#      the admin, whose token check needs `cryptography`);
#   2. non-root: the image's user is 65532:65532;
#   3. Trivy: no CRITICAL, no HIGH that has a fix, then a full report (rule 3);
#   4. smoke: against a throwaway Postgres, the image migrates, syncs and
#      serves with a read-only root filesystem, no capabilities and
#      no-new-privileges, as PID 1, and exits 0 on SIGTERM (rules 4 and 7).
#
# CI runs it on every pull request; it runs the same way on a laptop with
# Docker. Every container it starts is removed when it exits.
set -euo pipefail
# From the repo root wherever it's called from, so .trivyignore.yaml is found.
cd "$(dirname "$0")/.."

image="${1:-recipe-app-api:local}"
kind="${2:-api}"
case "$kind" in
  api) limit_bytes=150000000 ;;
  admin) limit_bytes=175000000 ;;
  *) echo "kind must be api or admin, not '$kind'" >&2; exit 2 ;;
esac
# Pinned by digest, as the Dockerfile's bases are (rule 8). TRIVY_DOCKER_ARGS
# adds `docker run` options, such as a proxy's CA certificate.
trivy_image="aquasec/trivy:0.69.1@sha256:1c78ed1ef824ab8bb05b04359d186e4c1229d0b3e67005faacb54a7d71974f73"
# Only backs the smoke test, so a tag is enough here. The same major version
# as production (Neon serves 18).
postgres_image="postgres:18"
# The vulnerability database, downloaded once and shared by the three passes
# (and kept between runs on a laptop).
trivy_cache="recipe-app-trivy-cache"

run_id="image-check-$$"
network="$run_id"
database="$run_id-postgres"
api="$run_id-api"

step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
fail() { printf '\033[31mFAIL: %s\033[0m\n' "$*" >&2; exit 1; }

cleanup() {
  docker rm -f "$api" "$database" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# ---------------------------------------------------------------- 1. size
step "Size of $image"
container="$(docker create "$image")"
unpacked="$(docker export "$container" | wc -c)"
docker rm "$container" >/dev/null
compressed="$(docker save "$image" | gzip -1 | wc -c)"
printf 'unpacked %d MB (limit %d MB), compressed %d MB\n' \
  $((unpacked / 1000000)) $((limit_bytes / 1000000)) $((compressed / 1000000))
((unpacked < limit_bytes)) || fail "the image is $((unpacked / 1000000)) MB unpacked, over the $((limit_bytes / 1000000)) MB limit"

# ------------------------------------------------------------ 2. non-root
step "Runs as non-root"
user="$(docker inspect -f '{{.Config.User}}' "$image")"
[[ "$user" == "65532:65532" ]] || fail "the image runs as '${user:-root}', not 65532:65532"
echo "user $user"

# ---------------------------------------------------------------- 3. Trivy
# --ignore-unfixed applies to every severity, so the policy is two passes
# plus a report that never fails (ADR-0015 rule 3).
trivy() {
  local ignore=()
  [[ -f .trivyignore.yaml ]] && ignore=(--ignorefile /work/.trivyignore.yaml)
  # shellcheck disable=SC2086 # TRIVY_DOCKER_ARGS is a list of options
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:/work:ro" \
    -v "$trivy_cache:/root/.cache" \
    ${TRIVY_DOCKER_ARGS:-} "$trivy_image" image --quiet --scanners vuln "${ignore[@]}" "$@" "$image"
}
step "Trivy: any CRITICAL fails"
trivy --severity CRITICAL --exit-code 1 || fail "Trivy found a CRITICAL vulnerability"
step "Trivy: a HIGH with a fix fails"
trivy --severity HIGH --ignore-unfixed --exit-code 1 || fail "Trivy found a HIGH vulnerability that has a fix"
step "Trivy: every finding (report only)"
trivy --severity UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL --exit-code 0

# ---------------------------------------------------------------- 4. smoke
locked_down=(--read-only --cap-drop ALL --security-opt no-new-privileges:true)

if [[ "$kind" == admin ]]; then
  step "Smoke: admin, read-only"
  # Nothing here is secret: a made-up team, audience, role list and origin
  # key. The
  # admin opens no database connection until a signed request arrives.
  smoke_key="$(printf 'k%.0s' $(seq 43))"
  docker run -d --name "$api" "${locked_down[@]}" -p 127.0.0.1::8080 \
    -e DATABASE_URL="postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none" \
    -e ACCESS_TEAM_DOMAIN=check.cloudflareaccess.com \
    -e ACCESS_AUDIENCE="$(printf 'a%.0s' $(seq 64))" \
    -e ADMIN_ROLES='{"check@example.com": "reader"}' \
    -e ADMIN_ORIGIN_AUTH_KEYS="$smoke_key" \
    "$image" >/dev/null
  admin_port="$(docker port "$api" 8080/tcp | head -1 | cut -d: -f2)"
  for _ in $(seq 60); do
    curl -fs "http://127.0.0.1:$admin_port/healthz" >/dev/null 2>&1 && break
    sleep 1
  done
  curl -fsS "http://127.0.0.1:$admin_port/healthz" || { docker logs "$api"; fail "/healthz did not answer 200"; }
  echo
  # Without the origin key nothing but /healthz is served (ADR-0028 rule 5).
  for path in /api/me /; do
    status="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$admin_port$path")"
    [[ "$status" == 403 ]] || { docker logs "$api"; fail "$path without the origin key got $status, not 403"; }
  done
  # With the key but no Access token, the API and the screens both get 401.
  for path in /api/me /; do
    status="$(curl -s -o /dev/null -w '%{http_code}' -H "X-Origin-Auth: $smoke_key" "http://127.0.0.1:$admin_port$path")"
    [[ "$status" == 401 ]] || { docker logs "$api"; fail "$path with the key but unsigned got $status, not 401"; }
  done
  echo "healthz answered; no key got 403; key but unsigned got 401"
  step "Smoke: SIGTERM exits 0"
  docker stop -t 30 "$api" >/dev/null
  code="$(docker inspect -f '{{.State.ExitCode}}' "$api")"
  [[ "$code" == 0 ]] || { docker logs "$api"; fail "the admin exited $code on SIGTERM, not 0"; }
  echo "exit code 0"
  step "All checks passed for $image"
  exit 0
fi
url="postgresql+asyncpg://recipe_app:recipe_app@$database:5432/recipe_app"

step "Smoke: a throwaway Postgres"
docker network create "$network" >/dev/null
docker run -d --name "$database" --network "$network" \
  -e POSTGRES_USER=recipe_app -e POSTGRES_PASSWORD=recipe_app -e POSTGRES_DB=recipe_app \
  "$postgres_image" >/dev/null
for _ in $(seq 60); do
  docker exec "$database" pg_isready -U recipe_app -d recipe_app -h 127.0.0.1 >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$database" pg_isready -U recipe_app -d recipe_app -h 127.0.0.1 >/dev/null || fail "Postgres did not start"

step "Smoke: db migrate, read-only"
docker run --rm --network "$network" "${locked_down[@]}" -e DATABASE_URL="$url" "$image" db migrate \
  || fail "db migrate failed"
step "Smoke: db sync, read-only"
docker run --rm --network "$network" "${locked_down[@]}" -e DATABASE_URL="$url" "$image" db sync \
  || fail "db sync failed"

step "Smoke: serve, read-only"
# Not a secret: a throwaway signing key for this run only.
docker run -d --name "$api" --network "$network" "${locked_down[@]}" \
  -p 127.0.0.1::8000 -p 127.0.0.1::9000 \
  -e DATABASE_URL="$url" -e CURSOR_ACTIVE_KID=check \
  -e CURSOR_SIGNING_KEYS='{"check": "U38X7jknf4nxqUX790WM6LqAF_T96KlF6LpFsw0WxrU="}' \
  -e READINESS_DRAIN_SECONDS=1 \
  "$image" >/dev/null
# Ports Docker picked, so two runs on one machine don't collide.
api_port="$(docker port "$api" 8000/tcp | head -1 | cut -d: -f2)"
metrics_port="$(docker port "$api" 9000/tcp | head -1 | cut -d: -f2)"
for _ in $(seq 60); do
  curl -fs "http://127.0.0.1:$api_port/readyz" >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS "http://127.0.0.1:$api_port/readyz" || { docker logs "$api"; fail "/readyz did not answer 200"; }
echo
curl -fsS -o /dev/null "http://127.0.0.1:$api_port/api/v1/recipes?q=dal" \
  || { docker logs "$api"; fail "the name search did not answer 200"; }
curl -fsS -X POST -H 'content-type: application/json' -d '{"ingredient_ids": ["potato"]}' \
  -o /dev/null "http://127.0.0.1:$api_port/api/v1/recipes/search" \
  || { docker logs "$api"; fail "the pantry search did not answer 200"; }
build_info="$(curl -fsS "http://127.0.0.1:$metrics_port/metrics" | grep '^recipe_app_build_info{')" \
  || fail "/metrics on the metrics port did not answer"
# The commit in the image's label is the one the pod reports (rule 5).
revision="$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")"
[[ "$build_info" == *"revision=\"$revision\""* ]] \
  || fail "recipe_app_build_info ($build_info) does not carry the image's revision label '$revision'"
echo "$build_info"
echo "readyz, both searches and metrics answered"

step "Smoke: SIGTERM exits 0"
# PID 1 with no init (rule 4): uvicorn re-raises the SIGTERM it caught, and
# the kernel drops a signal PID 1 has no handler for, so the exit code is 0.
# Under --init the same image exits 143, so this check must not add one.
docker stop -t 30 "$api" >/dev/null
code="$(docker inspect -f '{{.State.ExitCode}}' "$api")"
[[ "$code" == 0 ]] || { docker logs "$api"; fail "the API exited $code on SIGTERM, not 0"; }
echo "exit code 0"

step "All checks passed for $image"
