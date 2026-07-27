#!/bin/sh
# Root entrypoint for the backend container.
#
# Why this exists: docker-compose.yml bind-mounts ./output at /app/output so the
# SQLite roadmap DB survives container rebuilds. But that directory is owned by
# the host user (uid 501 on macOS), while the app runs as uid 1000 (see the
# USER line in backend/Dockerfile). Without correction SQLite cannot create or
# open roadmaps.db and init_db() aborts startup with
# "unable to open database file", leaving the container unhealthy.
#
# This runs as root, reconciles ownership/perms on the data dir, then drops
# privileges to the `app` user via gosu before handing control to uvicorn.
set -eu

DATA_DIR="/app/output"
DB_FILE="${DATA_DIR}/roadmaps.db"
APP_USER="app"

# 1. The bind mount must exist and be writable by uid 1000. chown + a 0775 mode
#    lets the app create roadmaps.db and its -wal/-shm sidecars without fuss.
mkdir -p "$DATA_DIR"
chown -R "$APP_USER":"$APP_USER" "$DATA_DIR"
chmod 0775 "$DATA_DIR"

# 2. If the DB file already exists (left over from a previous run or copied in
#    by the host), make sure it is owned by app and not read-only — otherwise
#    SQLite's first write transaction fails. A missing file is fine; init_db()
#    creates it on first boot.
if [ -f "$DB_FILE" ]; then
    chown "$APP_USER":"$APP_USER" "$DB_FILE"
    chmod 0664 "$DB_FILE"
    echo "entrypoint: existing roadmaps.db found, perms reconciled"
else
    echo "entrypoint: no roadmaps.db yet — will be created by init_db()"
fi

# 3. Drop root and run the real process as uid 1000.
exec gosu "$APP_USER" "$@"
