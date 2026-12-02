// When an org page should start (or switch) an impersonation on its own.
// Platform staff opening an org they don't belong to go straight in as its
// owner; staff already impersonating in another org switch to this one.

export const ENTRY_EXEMPT =
  /^\/(login|signup|reset|forgot|verify-email|auth|home|new|redirect_from_auth|embed|oauth|payments|backoffice|admin)(\/|$)/

export type EntryPlace = { slug: string | null; path: string; platform: boolean }

export type EntrySession = {
  status?: string
  data?: {
    user?: { is_backoffice_staff?: boolean } | null
    roles?: unknown
    impersonation?: { scope?: string | null; org?: { slug?: string | null } | null } | null
  } | null
}

/** "enter": start as this org's owner. "switch": leave the other org's
 *  impersonation for this one. null: nothing to do. */
export function autoEntryMode(session: EntrySession | null | undefined, where: EntryPlace | null): 'enter' | 'switch' | null {
  if (session?.status !== 'authenticated' || !where || where.platform || !where.slug || ENTRY_EXEMPT.test(where.path)) {
    return null
  }
  const data = session.data
  const impersonatedSlug = data?.impersonation?.org?.slug ?? null
  if (data?.impersonation) {
    // An org admin's "view as" never follows them into another org.
    if (data.impersonation.scope === 'org') return null
    return impersonatedSlug && impersonatedSlug !== where.slug ? 'switch' : null
  }
  const roles: any[] = Array.isArray(data?.roles) ? (data!.roles as any[]) : []
  if (data?.user?.is_backoffice_staff === true && !roles.some((r) => r?.org?.slug === where.slug)) return 'enter'
  return null
}

// ── moving the session to the org being opened (server side) ─────────────

/** Path of the route that starts (or moves) an impersonation for this org and comes back. */
export const ENTER_PATH = '/api/auth/impersonation/enter'
/** Set for a minute after a failed move, so the page loads instead of looping. */
export const ENTER_SKIP_COOKIE = 'LH_imp_skip'

export function enterUrl(slug: string, next: string): string {
  const params = new URLSearchParams({ org: slug, next: safeNext(next) })
  return `${ENTER_PATH}?${params.toString()}`
}

/** A same-origin path to come back to (never another site, never the route itself). */
export function safeNext(next: string | null | undefined): string {
  // Browsers drop tabs and newlines from URLs ("/\t/evil.example" becomes
  // "//evil.example"), so any control or space character refuses the path.
  // eslint-disable-next-line no-control-regex
  if (!next || /[\u0000-\u0020\u007f]/.test(next)) return '/'
  if (!next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return '/'
  if (next.startsWith('/api/')) return '/'
  return next
}

export type MoveCheck = {
  /** The org this page belongs to. */
  pageSlug: string | null
  pathname: string
  search: string
  method: string
  /** Sec-Fetch-Dest / Sec-Fetch-Mode of the request. */
  dest: string | null
  mode: string | null
  /** A Next.js client navigation or prefetch (RSC payload), not a page load. */
  rsc: boolean
  claims: { orgSlug: string | null; scope: string } | null
  skipSlug: string | null
}

/**
 * Where to send a page load whose impersonation belongs to another org:
 * through the route that moves the session here, so the page renders as this
 * org's member at once. Only a real page load moves it (a client navigation
 * in a tab left on the old org never does: that tab says the session moved
 * and lets the person choose). An admin's "view as" never follows them, and a
 * failed move isn't retried for a minute.
 */
export function impersonationMoveRedirect(c: MoveCheck): string | null {
  if (!c.claims || !c.claims.orgSlug || c.claims.scope !== 'platform') return null
  if (!c.pageSlug || c.claims.orgSlug === c.pageSlug) return null
  if (c.method !== 'GET' || c.rsc) return null
  if (c.dest !== null && c.dest !== 'document') return null
  if (c.mode !== null && c.mode !== 'navigate') return null
  if (ENTRY_EXEMPT.test(c.pathname)) return null
  if (c.skipSlug === c.pageSlug) return null
  return enterUrl(c.pageSlug, `${c.pathname}${c.search}`)
}
