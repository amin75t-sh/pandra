#!/bin/sh
# Periodic campaign planner tick: schedules due steps, closes goals/deadlines,
# requeues overdue deliveries and reconciles uncertain SMS sends. Idempotent.
set -eu
: "${CAMPAIGN_URL:=http://backend:8000/internal/campaigns/tick}"
: "${CAMPAIGN_INTERNAL_TOKEN:=}"
: "${CAMPAIGN_INTERVAL_SECONDS:=900}"
if [ -z "$CAMPAIGN_INTERNAL_TOKEN" ]; then
  echo "campaign-cron: WARNING - CAMPAIGN_INTERNAL_TOKEN is empty; requests will 403."
fi
while true; do
  http_code=$(curl -sS -o /tmp/campaign.json -w '%{http_code}' -X POST "$CAMPAIGN_URL" \
    -H "X-Internal-Token: $CAMPAIGN_INTERNAL_TOKEN" || echo "000")
  echo "campaign-cron: $(date -u +%FT%TZ) response ${http_code}: $(head -c 400 /tmp/campaign.json 2>/dev/null || echo '<no body>')"
  sleep "$CAMPAIGN_INTERVAL_SECONDS"
done
