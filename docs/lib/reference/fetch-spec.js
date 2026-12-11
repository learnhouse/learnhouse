import { API_BASE_URL } from './config'
import { memo } from '../memo'

/**
 * Fetch the live OpenAPI spec, once per build: every reference page shares
 * the same (~700 KB) document.
 *
 * Falls back to the committed snapshot so builds never fail when the API is
 * unreachable and `next dev` works offline. Refresh the snapshot with
 * `node scripts/update-openapi-snapshot.mjs`.
 */
export const getSpec = memo(async () => {
  try {
    const res = await fetch(`${API_BASE_URL}/openapi.json`)
    if (!res.ok) throw new Error(`spec fetch returned ${res.status}`)
    return await res.json()
  } catch (err) {
    console.warn('[reference] falling back to bundled OpenAPI snapshot:', err?.message)
    const { default: snapshot } = await import('./openapi.snapshot.json')
    return snapshot
  }
})
