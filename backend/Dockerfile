#
# FastAPI RAG "roadmap" backend.
#
# The build context is the REPO ROOT, not backend/ — app/main.py imports
# `backend.app.*` and the shared `ai.*` package, and resolves .env / output/
# relative to the project root, so /app has to mirror the repo layout:
#
#   docker build -f backend/Dockerfile -t sample-book-backend .
#
FROM python:3.11-slim AS base

# pip's index. The server is in Iran, where pypi.org downloads stall mid-file
# (ReadTimeoutError), so the default is Liara's PyPI mirror. Override for a
# build elsewhere: --build-arg PIP_INDEX_URL=https://pypi.org/simple
ARG PIP_INDEX_URL=https://package-mirror.liara.ir/repository/pypi/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Requirements first so editing code doesn't reinstall the dependency tree.
# backend/requirements.txt pulls in ../ai/requirements.txt, hence both files.
COPY backend/requirements.txt backend/requirements.txt
COPY ai/requirements.txt ai/requirements.txt
RUN pip install --index-url "$PIP_INDEX_URL" --timeout 60 --retries 10 -r backend/requirements.txt \
 && apt-get update \
 && apt-get install -y --no-install-recommends gosu \
 && rm -rf /var/lib/apt/lists/*

COPY backend/ backend/
COPY ai/ ai/
# Root entrypoint that reconciles bind-mount ownership/perms for /app/output
# (host uid vs. the container's uid 1000) before dropping to the `app` user.
COPY backend/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# output/ (SQLite) and ai/output/ (Chroma) are bind-mounted by compose; create
# them anyway so a bare `docker run` still boots, and make them writable by the
# non-root user. uid 1000 matches the usual first host user, which keeps
# bind-mount writes working on Linux (Docker Desktop maps ownership for you).
RUN mkdir -p output ai/output ai/books \
 && useradd --uid 1000 --create-home --shell /usr/sbin/nologin app \
 && chown -R app:app /app

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
# Runs as `app` — the entrypoint drops privileges with gosu before exec'ing this.

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"]

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
