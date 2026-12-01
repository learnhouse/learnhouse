// Public URL <-> Start route path. The browser shows org pages without the
// /orgs/<slug> prefix (proxy.ts rewrites them in Next); the router matches on
// the internal /orgs/$orgslug/... tree. Used by the router rewrite, the
// next/* shims and the server middleware, so every side maps paths the same way.

import type { AnyRouter, ParsedLocation } from '@tanstack/react-router'
import { isStartPublicPath } from './servedPaths'

export interface StartTenant {
  slug: string
  customDomain?: string
}

declare global {
  interface Window {
    __LH_TENANT__?: StartTenant | null
  }
}

// Top-level paths that are not org-scoped (hub, platform console, editor).
const UNSCOPED = ['/orgs/', '/editor', '/backoffice', '/home', '/account', '/billing', '/new', '/healthz', '/_']

function isUnscoped(pathname: string): boolean {
  return UNSCOPED.some((p) => pathname === p.replace(/\/$/, '') || pathname.startsWith(p.endsWith('/') ? p : `${p}/`))
}

/** Public pathname -> internal route pathname, or undefined when unchanged. */
export function toInternal(pathname: string, slug: string | undefined): string | undefined {
  if (!slug || isUnscoped(pathname)) return undefined
  return `/orgs/${slug}${pathname === '/' ? '' : pathname}`
}

/** Internal route pathname -> public pathname, or undefined when unchanged. */
export function toPublic(pathname: string): string | undefined {
  const m = pathname.match(/^\/orgs\/[^/]+(\/.*)?$/)
  return m ? m[1] || '/' : undefined
}

export function toPublicPathname(location: Pick<ParsedLocation, 'pathname'>): string {
  return toPublic(location.pathname) ?? location.pathname
}

export function currentSlug(): string | undefined {
  if (typeof window !== 'undefined') return window.__LH_TENANT__?.slug
  return (globalThis as { __lhStartTenant?: () => StartTenant | undefined }).__lhStartTenant?.()?.slug
}

/**
 * Whether a public path is served by the Start app. Anything else (pages still
 * on Next) is a full page load, so the ingress sends it to Next.
 */
export function isStartPath(router: AnyRouter, publicPathname: string): boolean {
  // Served here at all (the ingress sends the rest to Next)...
  if (!isStartPublicPath(publicPathname)) return false
  // ...and a real page, not just a layout that prefixes the path.
  const internal = toInternal(publicPathname, currentSlug()) ?? publicPathname
  const [, , found] = router.getMatchedRoutes(internal)
  if (!found || found.id === '__root__') return false
  const leaf = !found.children || (Array.isArray(found.children) ? found.children.length === 0 : Object.keys(found.children).length === 0)
  return leaf || found.id.endsWith('/')
}
