/**
 * Former organization addresses. An admin can change the org's slug (its
 * subdomain); the API keeps the old one and tells the proxy where it went.
 *
 * Every org host asks once per slug and pod, then answers come from memory:
 * a stale entry is served while one background fetch refreshes it, so only
 * a pod's very first request for a slug waits (and never longer than the
 * timeout: an API failure means "not moved").
 */

const SLUG_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i
const MOVED_TTL_MS = 5 * 60 * 1000
const CURRENT_TTL_MS = 60 * 1000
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
      return cache.get(slug)?.target ?? null
    }
  } catch {
    // Unreachable API: keep whatever we knew, don't cache the failure.
    return cache.get(slug)?.target ?? null
  }
  if (cache.size >= MAX_ENTRIES && !cache.has(slug)) cache.delete(cache.keys().next().value as string)
  cache.set(slug, { target, ts: now, ttl: target ? MOVED_TTL_MS : CURRENT_TTL_MS })
  return target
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
  if (hit) {
    if (now - hit.ts >= hit.ttl) void refresh(apiUrl, key, fetcher, now)
    return hit.target
  }
  return refresh(apiUrl, key, fetcher, now)
}

export function clearOrgMovedCache() {
  cache.clear()
  inflight.clear()
}
