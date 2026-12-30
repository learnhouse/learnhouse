# ── Build stage ──────────────────────────────────────────────────────────────
FROM oven/bun:1.5.0-alpine AS builder

WORKDIR /app

COPY package.json bun.lock ./
RUN bun install --frozen-lockfile

COPY tsconfig.json ./
COPY src/ ./src/

RUN bun run build

# ── Production dependencies ─────────────────────────────────────────────────
# Resolved from bun.lock, never re-resolved: a fresh `npm install` here would
# pick whatever versions the registry serves on the day of the build.
FROM oven/bun:1.5.0-alpine AS prod-deps

WORKDIR /app

COPY package.json bun.lock ./
RUN bun install --frozen-lockfile --production

# ── Production stage ────────────────────────────────────────────────────────
# Bun builds this, but Node runs it. @hocuspocus/server constructs crossws'
# Node adapter unconditionally, and that adapter throws on sight of Bun:
#   if ("Deno" in globalThis || "Bun" in globalThis) throw new Error(
#     "[crossws] Using Node.js adapter in an incompatible environment.")
# Measured on bun 1.4.0: the process dies at `new Server()` before it listens.
# Revisit when @hocuspocus/server picks its adapter at runtime.
FROM node:26.15.1-alpine3.24 AS runner
# Nothing here uses npm, and its own dependencies trail security fixes
RUN apk upgrade --no-cache \
    && rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx

WORKDIR /app

# Security: run as non-root
RUN addgroup -g 1001 -S collab && adduser -S collab -u 1001

COPY package.json ./
COPY --from=prod-deps /app/node_modules ./node_modules
COPY --from=builder /app/dist ./dist
# Enterprise plugin (boards), when the EE overlay put apps/collab/ee/ in the
# build context; the wildcard copies nothing in community builds. Node runs
# its .ts files directly (type stripping), and dist/plugins.js loads it.
COPY ee* ./ee/

ENV NODE_ENV=production
ENV COLLAB_PORT=4000

EXPOSE 4000

USER collab

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -q -O /dev/null "http://127.0.0.1:$COLLAB_PORT/health" || exit 1

CMD ["node", "dist/index.js"]
