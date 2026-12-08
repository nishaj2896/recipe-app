#!/usr/bin/env bash
# Production alerts as code (ADR-0027 rule 2). Run in Google Cloud Shell from
# a checkout of this repository:
#
#   bash deploy/monitoring/apply.sh
#
# It asks for the email address alerts go to, then creates, once each:
#   - an email notification channel "Stovekin alerts",
#   - an uptime check on https://api.stovekin.app/readyz every 5 minutes
#     from three regions,
#   - the two alert policies in this folder (API down, API errors above 5%).
# Anything that already exists is left alone, so running it again is safe.
# The address is never written to the repository.
set -euo pipefail

PROJECT="${PROJECT:-stovekin-prod-516811}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CHANNEL_NAME="Stovekin alerts"
CHECK_NAME="api.stovekin.app readyz"

gcloud services enable monitoring.googleapis.com --project="$PROJECT" --quiet

channel="$(gcloud beta monitoring channels list --project="$PROJECT" \
  --filter="displayName=\"${CHANNEL_NAME}\"" --format='value(name)' | head -n1)"
if [ -z "$channel" ]; then
  email="${ALERT_EMAIL:-}"
  if [ -z "$email" ]; then
    read -r -p "Email address for alerts: " email
  fi
  [[ "$email" == *@*.* ]] || { echo "That doesn't look like an email address." >&2; exit 1; }
  channel="$(gcloud beta monitoring channels create --project="$PROJECT" \
    --display-name="$CHANNEL_NAME" --type=email \
    --channel-labels="email_address=${email}" --format='value(name)')"
  echo "Created the email channel."
else
  echo "Email channel already there."
fi

check="$(gcloud monitoring uptime list-configs --project="$PROJECT" \
  --filter="displayName=\"${CHECK_NAME}\"" --format='value(name)' | head -n1)"
if [ -z "$check" ]; then
  gcloud monitoring uptime create "$CHECK_NAME" --project="$PROJECT" \
    --resource-type=uptime-url \
    --resource-labels="host=api.stovekin.app,project_id=${PROJECT}" \
    --protocol=https --path=/readyz --port=443 --validate-ssl=true \
    --status-codes=200 --period=5 --timeout=10 \
    --regions=usa-virginia,europe,asia-pacific > /dev/null
  check="$(gcloud monitoring uptime list-configs --project="$PROJECT" \
    --filter="displayName=\"${CHECK_NAME}\"" --format='value(name)' | head -n1)"
  echo "Created the uptime check."
else
  echo "Uptime check already there."
fi
check_id="${check##*/}"
[[ "$check_id" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "unexpected uptime check id: $check_id" >&2; exit 1; }

for file in uptime-policy.json error-rate-policy.json; do
  name="$(jq -r .displayName "${HERE}/${file}")"
  existing="$(gcloud monitoring policies list --project="$PROJECT" \
    --filter="displayName=\"${name}\"" --format='value(name)' | head -n1)"
  if [ -n "$existing" ]; then
    echo "Policy \"${name}\" already there (delete it in the console to re-create from ${file})."
    continue
  fi
  rendered="$(mktemp)"
  jq --arg check "$check_id" --arg channel "$channel" '
    .notificationChannels = [$channel]
    | .conditions |= map(
        if .conditionThreshold.filter then
          .conditionThreshold.filter |= sub("__CHECK_ID__"; $check)
        else . end)' "${HERE}/${file}" > "$rendered"
  gcloud monitoring policies create --project="$PROJECT" --policy-from-file="$rendered" > /dev/null
  rm -f "$rendered"
  echo "Created policy \"${name}\"."
done

echo
echo "Done. Alerts go to the email address above. For phone notifications too,"
echo "add the Google Cloud mobile app as a channel: Monitoring > Alerting >"
echo "Edit notification channels > Mobile Devices, then add it to both policies."
