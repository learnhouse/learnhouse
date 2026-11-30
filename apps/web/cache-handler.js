// Next.js data cache handler (next.config.js `cacheHandler`).
//
// This is Next's own file-system cache, unchanged, with one addition: tag
// revalidations are shared with every other web process through Redis
// (lib/cache/tagSync.cjs). Entries still live in each process's memory and
// disk, exactly where Next keeps them by default.
//
// Redis comes from LEARNHOUSE_REDIS_CONNECTION_STRING, the same variable the API
// reads (the single-container self-host image sets it for both). Without it,
// this behaves exactly like Next's default handler.

const FileSystemCache = require('next/dist/server/lib/incremental-cache/file-system-cache').default
const { createTagSync, normalizeRedisUrl } = require('./lib/cache/tagSync.cjs')

// Next refuses fetch entries over 2 MB with its own handler but skips that
// check for custom ones. Keep the limit so nothing changes in what is cached.
const FETCH_ENTRY_LIMIT = 2 * 1024 * 1024

function connect() {
  const url = normalizeRedisUrl(process.env.LEARNHOUSE_REDIS_CONNECTION_STRING)
  if (!url) return null
  const Redis = require('ioredis').default
  const options = {
    // Never queue commands behind a dead connection: a revalidation that can't
    // be shared is better dropped (the TTL still expires it) than delayed.
    enableOfflineQueue: false,
    maxRetriesPerRequest: 1,
    connectTimeout: 5000,
    retryStrategy: (times) => Math.min(times * 500, 10_000),
    lazyConnect: false,
  }
  return { pub: new Redis(url, options), sub: new Redis(url, { ...options, enableOfflineQueue: true }) }
}

const applyLocally = (tags, durations) =>
  FileSystemCache.prototype.revalidateTag.call(null, tags, durations)

// One subscriber per process: Next builds a handler per request.
const sync = (globalThis.__lhTagSync ??= createTagSync({ connect, apply: applyLocally }))

class LearnHouseCacheHandler extends FileSystemCache {
  constructor(ctx) {
    super(ctx)
    sync.start()
  }

  async set(key, data, ctx) {
    if (ctx && ctx.fetchCache && data && JSON.stringify(data).length > FETCH_ENTRY_LIMIT) return
    return super.set(key, data, ctx)
  }

  async revalidateTag(tags, durations) {
    await super.revalidateTag(tags, durations)
    const list = typeof tags === 'string' ? [tags] : tags || []
    sync.publish(list, durations)
  }
}

module.exports = LearnHouseCacheHandler
module.exports.default = LearnHouseCacheHandler
