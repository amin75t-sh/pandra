#!/bin/sh
# Sleeps until WINBACK_CRON_HOUR (UTC) each day, then POSTs WINBACK_URL with
# the internal auth token. Loops forever — this IS the container's process.
#
# Default 13 UTC = 16:30 Tehran, half an hour before the 17:00–21:00 send
# window the planner schedules into. An empty token is a valid (inert) state:
# the backend fails closed and every run gets a harmless 403.
set -eu

: "${WINBACK_URL:=http://backend:8000/internal/winback/tick}"
: "${WINBACK_CRON_HOUR:=13}"
: "${WINBACK_INTERNAL_TOKEN:=}"

if [ -z "$WINBACK_INTERNAL_TOKEN" ]; then
  echo "winback-cron: WARNING - WINBACK_INTERNAL_TOKEN is empty; every run will get 403 until it is set."
fi

echo "winback-cron: will POST $WINBACK_URL once a day at hour $WINBACK_CRON_HOUR (UTC)"

while true; do
  now_h=$(date -u +%H)
  now_m=$(date -u +%M)
  now_s=$(date -u +%S)
  # 10# forces base-10 parsing of a leading zero.
  now_seconds=$((10#$now_h * 3600 + 10#$now_m * 60 + 10#$now_s))
  target_seconds=$((10#$WINBACK_CRON_HOUR * 3600))

  if [ "$now_seconds" -ge "$target_seconds" ]; then
    sleep_seconds=$((86400 - now_seconds + target_seconds))
  else
    sleep_seconds=$((target_seconds - now_seconds))
  fi

  echo "winback-cron: sleeping ${sleep_seconds}s until next run"
  sleep "$sleep_seconds"

  echo "winback-cron: triggering tick at $(date -u +%FT%TZ)"
  http_code=$(curl -sS -o /tmp/resp.json -w '%{http_code}' -X POST "$WINBACK_URL" \
    -H "X-Internal-Token: $WINBACK_INTERNAL_TOKEN" || echo "000")
  echo "winback-cron: response ${http_code}: $(cat /tmp/resp.json 2>/dev/null || echo '<no body>')"

  sleep 2
done
