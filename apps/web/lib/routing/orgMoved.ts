/**
 * Former organization addresses. An admin can change the org's slug (its
 * subdomain); the API keeps the old one and tells the proxy where it went.
 *
 * Every org host asks once per slug and pod, then answers come from memory.
 * "Not moved" is served a little past its time while one background fetch
 * refreshes it, so a visited address never waits. "Moved" is never served past
 * its time: the org may have taken the address back. An unreachable API (or one
 * slower than the timeout) means "not moved".
 */

const SLUG_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i
// Short: while one pod still says x -> y and another already says y -> x, a
// visitor bounces between them. Only former addresses pay for the refresh.
const MOVED_TTL_MS = 10 * 1000
const CURRENT_TTL_MS = 60 * 1000
const CURRENT_MAX_STALE_MS = 5 * 60 * 1000
const MAX_ENTRIES = 5000
const cache = new Map<string, { target: string | null; ts: number; ttl: number }>()
const inflight = new Map<string, Promise<string | null>>()

async function lookup(apiUrl: string, slug: string, fetcher: typeof fetch, now: number): Promise<string | null> {
  let target: string | null = null
  try {
    const res = await fetcher(`${apiUrl}orgs/slug/${encodeURIComponent(slug)}/moved`, {
      signal: AbortSignal.timeout(1000),
      cache: 'no-store',
    })
    if (res.ok) {
      const data = await res.json()
      target = typeof data?.slug === 'string' && SLUG_RE.test(data.slug) && data.slug !== slug ? data.slug : null
    } else if (res.status !== 404) {
      return null
    }
  } catch {
    // Unreachable API: don't cache the failure.
    return null
  }
  remember(slug, target, now)
  // The answer names the org's current address, so that one has not moved: an
  // older "x moved to y" must not send this visitor straight back.
  if (target) remember(target.toLowerCase(), null, now)
  return target
}

function remember(slug: string, target: string | null, now: number) {
  if (cache.size >= MAX_ENTRIES && !cache.has(slug)) cache.delete(cache.keys().next().value as string)
  cache.set(slug, { target, ts: now, ttl: target ? MOVED_TTL_MS : CURRENT_TTL_MS })
}

function refresh(apiUrl: string, slug: string, fetcher: typeof fetch, now: number): Promise<string | null> {
  let p = inflight.get(slug)
  if (!p) {
    p = lookup(apiUrl, slug, fetcher, now).finally(() => inflight.delete(slug))
    inflight.set(slug, p)
  }
  return p
}

/** The org's current slug if `slug` is a former address, else null. */
export async function orgMovedTarget(
  apiUrl: string,
  slug: string,
  fetcher: typeof fetch = fetch,
  now: number = Date.now(),
): Promise<string | null> {
  const key = (slug || '').toLowerCase()
  if (!SLUG_RE.test(key)) return null
  const hit = cache.get(key)
  const age = hit ? now - hit.ts : 0
  if (hit && age < hit.ttl) return hit.target
  if (hit && !hit.target && age < CURRENT_MAX_STALE_MS) {
    void refresh(apiUrl, key, fetcher, now)
    return null
  }
  return refresh(apiUrl, key, fetcher, now)
}

export function clearOrgMovedCache() {
  cache.clear()
  inflight.clear()
}
