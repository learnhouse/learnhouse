// The site is built once, so live data (OpenAPI spec, releases, npm versions)
// is fetched once per build and shared by every page that reads it. Under
// Next.js the data cache and React's cache() did this per request.
export function memo(fn) {
  const results = new Map()
  return (...args) => {
    const key = JSON.stringify(args)
    if (!results.has(key)) {
      const p = Promise.resolve().then(() => fn(...args))
      // A failed call is retried by the next caller instead of cached.
      p.catch(() => results.delete(key))
      results.set(key, p)
    }
    return results.get(key)
  }
}
