// Shares Next.js cache tag revalidations between server processes.
//
// Every web pod keeps its own data cache (memory plus disk, Next's default).
// revalidateTag() only ever reached the pod that handled the request, so after
// an edit the other pods kept serving the old data until its TTL ran out
// (services/utils/ts/requests.ts called /api/revalidate twice and hoped).
//
// Now each revalidation is also written to Redis and announced on a channel.
// Every process applies what it hears to its own cache, so one call reaches all
// of them. Only invalidations travel; cached data stays local, so a cache hit
// costs no network round trip.
//
// Without a Redis URL, or while Redis is unreachable, everything behaves
// exactly as before (local revalidation only).

const CHANNEL = 'lh:next-cache:tags'
const HASH = 'lh:next-cache:tags'
// Old entries in the hash only matter to a process that was disconnected when
// they were published; a day covers any outage worth recovering from.
const HASH_TTL_SECONDS = 24 * 60 * 60

/**
 * @param {object} opts
 * @param {() => { pub: any, sub: any } | null} opts.connect  returns two Redis
 *   clients (one is put in subscriber mode), or null when there is no Redis
 * @param {(tags: string[], durations: object | undefined) => void} opts.apply
 *   applies a revalidation to this process's cache
 * @param {() => number} [opts.now]
 * @param {(msg: string, err?: unknown) => void} [opts.warn]
 */
function createTagSync({ connect, apply, now = Date.now, warn = (m, e) => console.warn(m, e ?? '') }) {
  const origin = `${process.pid}-${Math.random().toString(36).slice(2, 10)}`
  // Revalidations older than this process can't touch anything it cached.
  let lastSeen = now()
  let clients = null
  let warned = false

  const warnOnce = (msg, err) => {
    if (warned) return
    warned = true
    warn(msg, err)
  }

  const receive = (raw) => {
    let msg
    try {
      msg = JSON.parse(raw)
    } catch {
      return
    }
    if (!msg || !Array.isArray(msg.tags) || msg.origin === origin) return
    if (typeof msg.at === 'number') lastSeen = Math.max(lastSeen, msg.at)
    apply(msg.tags, msg.durations)
  }

  // After a (re)connect, pick up anything published while we weren't listening.
  const catchUp = async () => {
    if (!clients) return
    try {
      const all = await clients.pub.hgetall(HASH)
      const since = lastSeen
      for (const raw of Object.values(all || {})) {
        try {
          const msg = JSON.parse(raw)
          if (msg && typeof msg.at === 'number' && msg.at > since && msg.origin !== origin) receive(raw)
        } catch {
          // Skip an entry we can't read
        }
      }
    } catch (err) {
      warnOnce('[cache] could not read shared tag revalidations', err)
    }
  }

  const start = () => {
    if (clients !== null) return
    try {
      clients = connect()
    } catch (err) {
      clients = null
      warnOnce('[cache] Redis unavailable; tag revalidation stays local', err)
      return
    }
    if (!clients) return
    const { sub } = clients
    sub.on('message', (channel, raw) => {
      if (channel === CHANNEL) receive(raw)
    })
    sub.on('ready', () => {
      sub.subscribe(CHANNEL).then(catchUp, (err) => warnOnce('[cache] could not subscribe to tag revalidations', err))
    })
    for (const c of [clients.pub, sub]) c.on('error', (err) => warnOnce('[cache] Redis error; tag revalidation may stay local', err))
  }

  /** Called after this process revalidated tags itself. Never throws, never waits. */
  const publish = (tags, durations) => {
    start()
    if (!clients || !tags || tags.length === 0) return
    const at = now()
    const payload = JSON.stringify({ tags, durations, at, origin })
    const { pub } = clients
    const multi = pub.multi()
    for (const tag of tags) multi.hset(HASH, tag, JSON.stringify({ tags: [tag], durations, at, origin }))
    multi.expire(HASH, HASH_TTL_SECONDS)
    multi.publish(CHANNEL, payload)
    multi.exec().catch((err) => warnOnce('[cache] could not share a tag revalidation', err))
  }

  return { start, publish, receive, catchUp, origin }
}

/**
 * The Redis URL as the API's client reads it. Self-host installs set
 * redis://redis:6379/learnhouse; the Python client ignores a database path
 * that isn't a number and uses database 0, while ioredis would send SELECT NaN
 * and fail. Drop such a path so both sides use the same database.
 */
function normalizeRedisUrl(url) {
  if (!url) return url
  try {
    const u = new URL(url)
    const db = u.pathname.replace(/^\/+/, '')
    if (db && !/^\d+$/.test(db)) {
      u.pathname = ''
      return u.toString()
    }
    return url
  } catch {
    return url
  }
}

module.exports = { createTagSync, normalizeRedisUrl, CHANNEL, HASH }
