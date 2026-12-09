#!/usr/bin/env bash
# Builds the API image stamped with the commit it comes from (ADR-0015 rule 5):
#
#   scripts/image-build.sh [tag] [target]   defaults: recipe-app-api:local, api
#
# The target is `api` or `admin` (the recipe admin's image, ADR-0028 rule 4).
#
# The commit's sha goes into the OCI revision label and into
# recipe_app_build_info; the package version into the version label; the
# commit's time into the created label, so two builds of one commit match.
# Uncommitted changes are built but not named: the sha is HEAD's.
set -euo pipefail
cd "$(dirname "$0")/.."

tag="${1:-recipe-app-api:local}"
target="${2:-api}"
sha="$(git rev-parse HEAD)"
created="$(TZ=UTC0 git log -1 --format=%cd --date=format-local:%Y-%m-%dT%H:%M:%SZ HEAD)"
version="$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml | head -1)"

docker build --tag "$tag" --target "$target" \
  --build-arg GIT_SHA="$sha" \
  --build-arg APP_VERSION="${version:-unknown}" \
  --build-arg CREATED="$created" \
  .
echo "built $tag ($target) at ${sha:0:12} (version ${version:-unknown}, committed $created)"
