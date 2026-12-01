FROM oven/bun:1.4.5-alpine AS base

# Install dependencies only when needed
FROM base AS deps
RUN apk upgrade --no-cache && apk add --no-cache libc6-compat
WORKDIR /app

COPY package.json bun.lock* ./
RUN bun install --frozen-lockfile

# Rebuild the source code only when needed
FROM base AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

ENV NEXT_TELEMETRY_DISABLED=1

RUN rm -f .env*

# Remove Enterprise Edition folder for public/OSS builds, and drop an ee
# symlink that does not resolve inside the image (it points outside the build
# context), which would otherwise fail the build
ARG LEARNHOUSE_PUBLIC=false
RUN if [ "$LEARNHOUSE_PUBLIC" = "true" ] || { [ -L /app/ee ] && [ ! -e /app/ee ]; }; then rm -rf /app/ee; fi

# Commit sha from CI; lets Next tell deploys apart (see generateBuildId)
ARG BUILD_ID
ENV BUILD_ID=$BUILD_ID
# Type checking the whole app needs more than Node's default 4 GB heap.
RUN NODE_OPTIONS=--max-old-space-size=6144 bun run build

# TanStack Start build of the same sources (vite.config.mts). Built only when
# asked for (--target start-runner); the default target below stays Next.js.
FROM base AS start-builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN rm -f .env*
ARG LEARNHOUSE_PUBLIC=false
RUN if [ "$LEARNHOUSE_PUBLIC" = "true" ] || { [ -L /app/ee ] && [ ! -e /app/ee ]; }; then rm -rf /app/ee; fi
RUN bun run start:build

# Start server image: Nitro output on Bun. Serves only the paths the ingress
# sends it (start/lib/servedPaths.ts); public/ files stay on Next.js.
FROM oven/bun:1.4.5-alpine AS start-runner
WORKDIR /app
RUN apk upgrade --no-cache && apk add --no-cache curl
ENV NODE_ENV=production
RUN addgroup --system --gid 1001 nodejs && adduser --system --uid 1001 nextjs
COPY --from=start-builder --chown=nextjs:nodejs /app/.output ./.output
USER nextjs
EXPOSE 3000
ENV PORT=3000
ENV HOST=0.0.0.0
CMD ["bun", ".output/server/index.mjs"]

# Production image: the Next.js standalone server runs on Bun
FROM oven/bun:1.4.5-alpine AS runner
WORKDIR /app

RUN apk upgrade --no-cache && apk add --no-cache curl

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1

RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

COPY --from=builder --chown=nextjs:nodejs /app/public ./public

RUN mkdir .next
RUN chown nextjs:nodejs .next

COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

COPY --chown=nextjs:nodejs server-wrapper.js ./
RUN chmod +x server-wrapper.js

COPY --chown=nextjs:nodejs docker-entrypoint.sh ./
RUN chmod +x docker-entrypoint.sh

RUN rm -f public/runtime-config.js && touch runtime-config.json && chown nextjs:nodejs runtime-config.json

USER nextjs

EXPOSE 3000

ENV PORT=3000

ENTRYPOINT ["./docker-entrypoint.sh"]
