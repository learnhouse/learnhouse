/** An id from an embed URL: letters, digits, `_` and `-` only (uuids, prefixed or not). */
export function embedIdFromParam(raw: string | undefined): string | null {
  if (!raw) return null
  let id: string
  try {
    id = decodeURIComponent(raw)
  } catch {
    return null
  }
  return /^[A-Za-z0-9_-]{1,120}$/.test(id) ? id : null
}
