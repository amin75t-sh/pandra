#!/bin/sh
# Periodic free-credit monthly catch-up (resumable from the DB checkpoint,
# idempotent by month ref). Runs every 6 hours.
set -eu
: "${FREE_CREDIT_URL:=http://backend:8000/internal/free-credit/monthly-batch}"
: "${FREE_CREDIT_INTERNAL_TOKEN:=}"
: "${FREE_CREDIT_INTERVAL_SECONDS:=21600}"
if [ -z "$FREE_CREDIT_INTERNAL_TOKEN" ]; then
  echo "free-credit-cron: WARNING - FREE_CREDIT_INTERNAL_TOKEN is empty; requests will 403."
fi
while true; do
  http_code=$(curl -sS -o /tmp/freecredit.json -w '%{http_code}' -X POST "$FREE_CREDIT_URL" \
    -H "X-Internal-Token: $FREE_CREDIT_INTERNAL_TOKEN" || echo "000")
  echo "free-credit-cron: $(date -u +%FT%TZ) response ${http_code}: $(head -c 400 /tmp/freecredit.json 2>/dev/null || echo '<no body>')"
  sleep "$FREE_CREDIT_INTERVAL_SECONDS"
done
