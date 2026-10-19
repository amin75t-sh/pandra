#
# React 19 + Vite frontend ("curve"). Build context is this directory:
#
#   docker build -t sample-book-front front/curve
#
FROM node:22-alpine AS deps
WORKDIR /app
# pnpm pinned rather than via corepack: package.json has no packageManager field,
# so corepack would resolve a version at build time (and prompt on download).
RUN npm install --global pnpm@10
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

# `pnpm dev --host` target used by docker-compose.dev.yml; source is bind-mounted
# over /app there, which is why this stage carries dependencies but no code.
FROM deps AS dev
EXPOSE 5173
CMD ["pnpm", "dev", "--host", "0.0.0.0", "--port", "5173"]

FROM deps AS build
# Empty default: the app then calls /api/... on its own origin and nginx proxies
# to the backend. Vite loads .env.production after the committed .env, so writing
# the file here is what makes the override actually win.
ARG VITE_API_BASE=""
# Build id for the update sheet. Empty => vite.config.ts stamps the UTC build
# time. An override must keep that timestamp first (e.g. 20261004120000-<sha>):
# the backend orders releases by plain string comparison.
ARG APP_VERSION=""
# "true" shows the final exam bank (Home card and /app/final-exams); anything
# else hides it. The backend has its own FINAL_EXAM_ENABLED: turn on both.
ARG VITE_FINAL_EXAM_ENABLED=""
COPY . .
RUN printf 'VITE_API_BASE=%s\n' "$VITE_API_BASE" > .env.production \
 && if [ -n "$APP_VERSION" ]; then printf 'VITE_APP_VERSION=%s\n' "$APP_VERSION" >> .env.production; fi \
 && printf 'VITE_FINAL_EXAM_ENABLED=%s\n' "$VITE_FINAL_EXAM_ENABLED" >> .env.production \
 && pnpm build

FROM nginx:alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
# Announces this build to the backend on startup (see the script). The nginx
# entrypoint skips scripts that aren't executable, so the mode is set here
# rather than trusted from the build context.
COPY docker/40-register-release.sh /docker-entrypoint.d/40-register-release.sh
RUN chmod +x /docker-entrypoint.d/40-register-release.sh
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget --quiet --spider http://127.0.0.1/ || exit 1
