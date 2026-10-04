#!/bin/sh
# Announces the build this container serves to the backend, so every deploy
# shows up in the admin panel's "نسخه‌های اپ" list and learners on older builds
# get the update sheet (backend/app/api/routes/app_release.py).
#
# The nginx image runs every executable *.sh in /docker-entrypoint.d/ before it
# starts nginx. This one never holds that up: the POST retries in the
# background (the backend may still be starting) and the script returns at once.
#
# Re-announcing a build the backend already knows is harmless — it only marks
# it as the one live now, which is exactly what a rollback should do.
set -eu

VERSION_FILE="${APP_RELEASE_VERSION_FILE:-/usr/share/nginx/html/version.json}"
URL="${APP_RELEASE_REGISTER_URL:-http://backend:8000/internal/app-releases}"
TOKEN="${APP_RELEASE_INTERNAL_TOKEN:-}"
ATTEMPTS="${APP_RELEASE_REGISTER_ATTEMPTS:-30}"

if [ -z "$TOKEN" ]; then
    echo "register-release: APP_RELEASE_INTERNAL_TOKEN is unset; this build is not announced"
    exit 0
fi
if [ ! -f "$VERSION_FILE" ]; then
    echo "register-release: $VERSION_FILE is missing; nothing to announce" >&2
    exit 0
fi

VERSION=$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$VERSION_FILE")
if [ -z "$VERSION" ]; then
    echo "register-release: no version in $VERSION_FILE" >&2
    exit 0
fi

(
    i=1
    while [ "$i" -le "$ATTEMPTS" ]; do
        if wget -q -O /dev/null \
            --header "Content-Type: application/json" \
            --header "X-Internal-Token: $TOKEN" \
            --post-data "{\"version\":\"$VERSION\"}" \
            "$URL"; then
            echo "register-release: announced $VERSION"
            exit 0
        fi
        i=$((i + 1))
        sleep 10
    done
    echo "register-release: gave up announcing $VERSION after $ATTEMPTS attempts" >&2
) &

exit 0
