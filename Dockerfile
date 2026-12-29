# ───────────────────────────────────────────────
# Stage 1: Frontend dependency install
# ───────────────────────────────────────────────
FROM oven/bun:1.5.0-alpine AS frontend-deps
RUN apk upgrade --no-cache && apk add --no-cache libc6-compat
WORKDIR /app

COPY apps/web/package.json apps/web/bun.lock* ./
RUN bun install --frozen-lockfile

# ───────────────────────────────────────────────
# Stage 2: Frontend build
# ───────────────────────────────────────────────
FROM oven/bun:1.5.0-alpine AS frontend-builder
WORKDIR /app
COPY --from=frontend-deps /app/node_modules ./node_modules
COPY apps/web .

# Disable telemetry during build
ENV NEXT_TELEMETRY_DISABLED=1

# Remove .env files to avoid leaking secrets into the build
RUN rm -f .env*

# Remove Enterprise Edition folder for public builds (@ee/* falls back to
# ee-stub), and drop an ee symlink that does not resolve inside the image
ARG LEARNHOUSE_PUBLIC=false
RUN if [ "$LEARNHOUSE_PUBLIC" = "true" ] || { [ -L /app/ee ] && [ ! -e /app/ee ]; }; then rm -rf /app/ee; fi

# Commit sha from CI; lets Next tell deploys apart (see generateBuildId)
ARG BUILD_ID
ENV BUILD_ID=$BUILD_ID
RUN bun run build

# ───────────────────────────────────────────────
# Stage 3: Frontend production image
# ───────────────────────────────────────────────
FROM oven/bun:1.5.0-alpine AS frontend-runner
WORKDIR /app

COPY --from=frontend-builder /app/public ./public

# Leverage output traces to reduce image size
COPY --from=frontend-builder /app/.next/standalone ./
COPY --from=frontend-builder /app/.next/static ./.next/static

# Copy server wrapper for runtime environment variable injection
COPY apps/web/server-wrapper.js ./

# The final image runs the web app as uid 1001. The code stays root-owned
# (read-only for the app); it only gets what it writes at runtime: the page
# cache in .next, and the runtime config the wrapper generates on each start.
RUN rm -f public/runtime-config.js \
    && touch runtime-config.json \
    && chown -R 1001:1001 .next public runtime-config.json

# ───────────────────────────────────────────────
# Stage 4: Collab server build
# ───────────────────────────────────────────────
FROM oven/bun:1.5.0-alpine AS collab-builder
WORKDIR /app

COPY apps/collab/package.json apps/collab/bun.lock* ./
RUN bun install --frozen-lockfile

COPY apps/collab/tsconfig.json ./
COPY apps/collab/src/ ./src/

RUN bun run build

# ───────────────────────────────────────────────
# Stage 5: Node and pm2
# ───────────────────────────────────────────────
# Node (for pm2 and collab) comes from the official image, not Alpine's nodejs
# package, which trails Node security releases by weeks. Pinned so Renovate
# raises the bump alongside the collab image. npm is only needed to install pm2,
# so it stays in this stage and its own dependencies never ship.
FROM node:26.15.1-alpine3.24 AS pm2
RUN npm install -g pm2@7.1.4

# ───────────────────────────────────────────────
# Stage 6: Final image combining frontend + backend + collab
# ───────────────────────────────────────────────
FROM python:3.14.11-alpine3.24 AS runner

COPY --from=pm2 /usr/local/bin/node /usr/local/bin/node
COPY --from=pm2 /usr/local/lib/node_modules/pm2 /usr/local/lib/node_modules/pm2

# Apply the stable distribution's security updates at build time. The Python
# image can be published before a newer package fix reaches Alpine's mirrors.
# su-exec lets the start script, which runs as root, start the apps as uid 1001.
RUN apk upgrade --no-cache \
    && apk add --no-cache nginx curl netcat-openbsd ca-certificates bash libstdc++ libatomic ffmpeg su-exec \
    && ln -s ../lib/node_modules/pm2/bin/pm2 /usr/local/bin/pm2 \
    && mkdir -p /run/nginx \
    && addgroup -S -g 1001 learnhouse \
    && adduser -S -D -u 1001 -G learnhouse -h /home/learnhouse learnhouse

# Only uv is needed to manage the backend environment at runtime.
RUN python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip

COPY --from=frontend-deps /usr/local/bin/bun /usr/local/bin/bun
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /uvx /bin/

# If requires-python in apps/api/pyproject.toml does not match this image's
# Python, fail the build. By default uv would download a second Python instead.
ENV UV_PYTHON_DOWNLOADS=never

# Copy the frontend standalone build
COPY --from=frontend-runner /app /app/web

# Backend: install deps first (better layer caching)
WORKDIR /app/api
COPY ./apps/api/uv.lock ./apps/api/pyproject.toml ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY ./apps/api ./

# Remove Enterprise Edition folder for public builds
ARG LEARNHOUSE_PUBLIC=false
RUN if [ "$LEARNHOUSE_PUBLIC" = "true" ]; then rm -rf /app/api/ee; fi

# Collab server: copy built JS + production deps
WORKDIR /app/collab
COPY --from=collab-builder /app/dist ./dist
COPY apps/collab/package.json apps/collab/bun.lock* ./
RUN bun install --frozen-lockfile --production

# Copy configs and scripts
WORKDIR /app
COPY ./docker/nginx.conf /etc/nginx/http.d/default.conf
COPY ./apps/api/docker-entrypoint.sh /app/api/docker-entrypoint.sh
COPY ./docker/start.sh /app/start.sh
COPY ./docker/run-as-learnhouse.sh /usr/local/bin/run-as-learnhouse
COPY ./docker/uv.sh /usr/local/bin/uv
COPY ./LICENSE ./NOTICE /app/
RUN chmod +x /app/api/docker-entrypoint.sh /app/start.sh /app/api/bin/learnhouse-lms-import \
        /usr/local/bin/run-as-learnhouse /usr/local/bin/uv \
    && ln -s /app/api/bin/learnhouse-lms-import /usr/local/bin/learnhouse-lms-import

# The web app, API and collab server run as uid 1001 (see start.sh). The code
# and the Python environment stay root-owned; the API only gets the folders it
# writes to. New volumes mounted there start with this ownership.
RUN mkdir -p /app/api/content /app/api/logs /app/api/data \
    && chown -R 1001:1001 /app/api/content /app/api/logs /app/api/data

# PYTHONDONTWRITEBYTECODE: the image ships read-only source and gains nothing
# from writing .pyc files back into it. It also keeps __pycache__ out of the
# enterprise tree, where stale bytecode could otherwise shadow a source file
# that verifies clean against the signed manifest.
# UV_NO_SYNC: `uv run` uses the environment built above as it is. It never
# installs development packages, rewrites uv.lock or needs the network.
ENV UV_NO_SYNC=1
LABEL org.opencontainers.image.vendor="LearnHouse, Inc." \
      org.opencontainers.image.authors="LearnHouse, Inc." \
      org.opencontainers.image.url="https://www.learnhouse.app" \
      org.opencontainers.image.licenses="AGPL-3.0"

ENV PORT=8000 LEARNHOUSE_PORT=9000 COLLAB_PORT=4000 HOSTNAME=0.0.0.0 LEARNHOUSE_OSS=true NEXT_PUBLIC_LEARNHOUSE_OSS=true PYTHONDONTWRITEBYTECODE=1

EXPOSE 80 9000 4000

# Goes through nginx to the API, which also checks its database connection
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
  CMD curl -fsS -o /dev/null http://127.0.0.1/api/v1/health || exit 1

CMD ["sh", "/app/start.sh"]
