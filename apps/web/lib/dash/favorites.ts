// The rules for the sidebar's favorites. The list lives on the account
// (/users/me/preferences) and covers every organization the member is in.

export interface Favorite {
  org_id: number
  kind: 'course' | 'page'
  /** A course uuid, or the key of a dashboard page. */
  ref: string
  label: string
  image?: string | null
}

export const MAX_FAVORITES = 100

export const sameFavorite = (a: Pick<Favorite, 'org_id' | 'kind' | 'ref'>, b: Pick<Favorite, 'org_id' | 'kind' | 'ref'>) =>
  a.org_id === b.org_id && a.kind === b.kind && a.ref === b.ref

export function parseFavorites(raw: unknown): Favorite[] {
  if (!Array.isArray(raw)) return []
  return raw.filter(
    (f) => f && typeof f.org_id === 'number' && (f.kind === 'course' || f.kind === 'page') && typeof f.ref === 'string',
  )
}

/** Add it at the end, or take it out. A full list drops its oldest entry. The
 *  same change can be applied twice: it says what should be true, not "flip". */
export function withFavorite(list: Favorite[], favorite: Favorite, starred: boolean): Favorite[] {
  const listed = list.some((f) => sameFavorite(f, favorite))
  if (listed === starred) return list
  return starred ? [...list, favorite].slice(-MAX_FAVORITES) : list.filter((f) => !sameFavorite(f, favorite))
}
