#!/usr/bin/env bash
# Decides whether a deploy run (the API or the recipe admin) may go on when main has moved past its
# commit (ADR-0026 rule 4).
#
#   scripts/deploy-tip.sh                  # in the workflow: GITHUB_REPOSITORY,
#                                          # GITHUB_SHA and GH_TOKEN set
#   printf 'docs/x.md\n' | scripts/deploy-tip.sh --deployable   # tests
#
# A run stops when a newer commit on main will deploy itself, so an older
# commit never goes live over a newer one. A newer commit starts a deploy
# only if it changes a path in the workflow's `on.push.paths`. When every
# commit after this one changes none of them (a docs-only merge), no newer
# run exists, and stopping would leave this commit's changes undeployed. Then
# this run goes on: what it deploys is identical to main's tip.
set -euo pipefail

# The paths in each deploy workflow's `on.push.paths`; tests/test_deploy_tip.py
# checks every one of them is covered here. DEPLOY_WORKFLOW names the
# workflow: deploy.yml (the API, the default) or deploy-admin.yml (the recipe
# admin, ADR-0028 rule 5). In a case pattern, * also matches "/".
deployable() {
  local file
  while IFS= read -r file; do
    case "${DEPLOY_WORKFLOW:-deploy.yml}" in
      deploy.yml)
        case "$file" in
          src/* | migrations/* | data/* | Dockerfile | pyproject.toml | uv.lock | \
            alembic.ini | .dockerignore | scripts/image-build.sh | \
            scripts/image-check.sh | .github/workflows/deploy.yml)
            return 0
            ;;
        esac
        ;;
      deploy-admin.yml)
        case "$file" in
          src/* | web/admin/* | web/src/rules/* | web/package.json | \
            web/package-lock.json | web/vite.admin.config.ts | Dockerfile | \
            pyproject.toml | uv.lock | .dockerignore | scripts/image-build.sh | \
            scripts/image-check.sh | scripts/deploy-tip.sh | \
            .github/workflows/deploy-admin.yml)
            return 0
            ;;
        esac
        ;;
      *)
        echo "DEPLOY_WORKFLOW must be deploy.yml or deploy-admin.yml" >&2
        exit 2
        ;;
    esac
  done
  return 1
}

if [ "${1:-}" = "--deployable" ]; then
  deployable
  exit
fi

tip="$(gh api "repos/${GITHUB_REPOSITORY}/commits/main" --jq .sha)"
if [ "$tip" = "$GITHUB_SHA" ]; then
  echo "This is the newest commit on main."
  exit 0
fi

compare="$(gh api "repos/${GITHUB_REPOSITORY}/compare/${GITHUB_SHA}...${tip}")"
status="$(jq -r .status <<<"$compare")"
count="$(jq '.files | length' <<<"$compare")"
# The compare API lists at most 300 files; past that, the list can't prove
# that nothing deployable changed.
if [ "$status" != "ahead" ] || [ "$count" -ge 300 ]; then
  echo "::error::main has moved on to ${tip:0:7} and its changes since ${GITHUB_SHA:0:7} can't be listed (${status}, ${count} files). Nothing is deployed; run the deploy on main by hand."
  exit 1
fi
# Both names of a renamed file: moving a file out of data/ changes what is
# deployed as much as editing it does.
if jq -r '.files[] | .filename, (.previous_filename // empty)' <<<"$compare" | deployable; then
  echo "::error::main has moved on to ${tip:0:7}. This run (${GITHUB_SHA:0:7}) stops here; the run for the newest commit deploys it."
  exit 1
fi
echo "::notice::main has moved on to ${tip:0:7}, but nothing after ${GITHUB_SHA:0:7} changes what is deployed, so this run goes on and deploys what main holds."
