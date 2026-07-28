#!/bin/sh
# Root entrypoint for the backend container.
#
# Why this exists: docker-compose bind-mounts host directories (./output for the
# SQLite DB, ./ai/output for the Chroma vector store) so data survives container
# rebuilds. But those directories are owned by the host user (uid 501 on macOS),
# while the app runs as uid 1000 (see the USER line in backend/Dockerfile).
# Without correction SQLite cannot open roadmaps.db and ChromaDB's Rust bindings
# throw "Permission denied (os error 13)" on chroma.sqlite3 — init_db() aborts
# and every textbook-grounded answer 500s.
#
# This runs as root, reconciles ownership/perms on each data dir, then drops
# privileges to the `app` user via gosu before handing control to uvicorn.
set -eu

DB_DIR="/app/output"
DB_FILE="${DB_DIR}/roadmaps.db"
CHROMA_DIR="/app/ai/output"      # vector store lives at ${CHROMA_DIR}/chroma_db
APP_USER="app"

# Reconcile one bind-mounted data directory: ensure it exists and is owned by
# the app user so the container's uid 1000 can read AND write it.
reconcile_dir() {
    dir="$1"
    mkdir -p "$dir"
    chown -R "$APP_USER":"$APP_USER" "$dir"
    chmod 0775 "$dir"
}

# 1. SQLite roadmap/auth/tutor database dir.
reconcile_dir "$DB_DIR"

# 2. If the DB file already exists (left over from a previous run or copied in
# by the host), make sure it is owned by app and not read-only — otherwise
# SQLite's first write transaction fails. A missing file is fine; init_db()
# creates it on first boot.
if [ -f "$DB_FILE" ]; then
    chown "$APP_USER":"$APP_USER" "$DB_FILE"
    chmod 0664 "$DB_FILE"
    echo "entrypoint: existing roadmaps.db found, perms reconciled"
else
    echo "entrypoint: no roadmaps.db yet — will be created by init_db()"
fi

# 3. Chroma vector store dir. The Rust bindings need read+write on the sqlite
# file AND the HNSW segment subdirs, so chown the whole tree recursively. The
# store is generated on the host by ai/cli scripts (host uid); without this,
# chromadb.PersistentClient fails with os error 13.
reconcile_dir "$CHROMA_DIR"
echo "entrypoint: chroma store perms reconciled at ${CHROMA_DIR}/chroma_db"

# 4. Drop root and run the real process as uid 1000.
exec gosu "$APP_USER" "$@"
