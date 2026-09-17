#!/bin/sh
# Sleeps until DAILY_CHALLENGE_CRON_HOUR (UTC) each day, then POSTs
# DAILY_CHALLENGE_URL with the internal auth token. Loops forever — this IS
# the container's process (docker-compose runs it with restart: unless-stopped).
#
# An empty DAILY_CHALLENGE_INTERNAL_TOKEN is a valid (if inert) state: the
# backend's internal endpoint fails closed on an empty token, so this just
# gets a harmless 403 every day until a real secret is exported — it does not
# crash-loop the container.
set -eu

: "${DAILY_CHALLENGE_URL:=http://backend:8000/internal/daily-challenge/generate}"
: "${DAILY_CHALLENGE_CRON_HOUR:=0}"
: "${DAILY_CHALLENGE_INTERNAL_TOKEN:=}"

if [ -z "$DAILY_CHALLENGE_INTERNAL_TOKEN" ]; then
  echo "daily-challenge-cron: WARNING - DAILY_CHALLENGE_INTERNAL_TOKEN is empty; every run will get 403 until it is set (see docker-compose.yml)."
fi

echo "daily-challenge-cron: will POST $DAILY_CHALLENGE_URL once a day at hour $DAILY_CHALLENGE_CRON_HOUR (UTC)"

while true; do
  now_h=$(date -u +%H)
  now_m=$(date -u +%M)
  now_s=$(date -u +%S)
  # 10# forces base-10 parsing — a leading zero (e.g. "08") would otherwise be
  # read as an invalid octal digit by POSIX sh arithmetic.
  now_seconds=$((10#$now_h * 3600 + 10#$now_m * 60 + 10#$now_s))
  target_seconds=$((10#$DAILY_CHALLENGE_CRON_HOUR * 3600))

  if [ "$now_seconds" -ge "$target_seconds" ]; then
    sleep_seconds=$((86400 - now_seconds + target_seconds))
  else
    sleep_seconds=$((target_seconds - now_seconds))
  fi

  echo "daily-challenge-cron: sleeping ${sleep_seconds}s until next run"
  sleep "$sleep_seconds"

  echo "daily-challenge-cron: triggering generation at $(date -u +%FT%TZ)"
  http_code=$(curl -sS -o /tmp/resp.json -w '%{http_code}' -X POST "$DAILY_CHALLENGE_URL" \
    -H "X-Internal-Token: $DAILY_CHALLENGE_INTERNAL_TOKEN" || echo "000")
  echo "daily-challenge-cron: response ${http_code}: $(cat /tmp/resp.json 2>/dev/null || echo '<no body>')"

  # Guard against a run that finishes within the same second the target hour
  # started (sleep_seconds could round to 0 next loop) — never busy-loop.
  sleep 2
done
