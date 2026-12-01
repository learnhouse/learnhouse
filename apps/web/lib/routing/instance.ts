// Instance info and tenant lookups shared by every request router (Next's
// proxy.ts and the TanStack Start request middleware). No framework imports.

import { getAPIUrl } from '../../services/config/config'
import type { InstanceInfo, ResolvedTenant } from './decideRoute'

// =============================================================================
// Instance info
// =============================================================================

// Cached instance info from backend (30-second TTL). Once the cache holds a
// real answer, a stale entry is served immediately while one shared background
// fetch refreshes it, so no request waits on /instance/info after the first.
let _instanceCache: { data: InstanceInfo; ts: number } | null = null
let _instanceFetch: Promise<InstanceInfo> | null = null
const INSTANCE_CACHE_TTL = 30 * 1000
// How long a failed lookup is remembered, so an API outage doesn't make every
// request sit out the 3 s timeout.
const INSTANCE_RETRY_AFTER = 5 * 1000

export const FALLBACK_INSTANCE_INFO: InstanceInfo = {
  multi_org_enabled: false,
  default_org_slug: 'default',
  mode: 'oss',
  tenancy: 'single',
  frontend_domain: 'localhost:3000',
  top_domain: 'localhost',
  fallback: true,
}

function fetchInstanceInfo(): Promise<InstanceInfo> {
  if (_instanceFetch) return _instanceFetch
  _instanceFetch = (async () => {
    try {
      const apiUrl = getAPIUrl()
      const res = await fetch(`${apiUrl}instance/info`, { signal: AbortSignal.timeout(3000) })
      if (res.ok) {
        const raw = await res.json()
        // Older backends only return `multi_org_enabled`; derive `tenancy`.
        const tenancy: 'multi' | 'single' =
          raw.tenancy === 'multi' || raw.multi_org_enabled ? 'multi' : 'single'
        _instanceCache = { data: { ...raw, tenancy }, ts: Date.now() }
        return _instanceCache.data
      }
    } catch {
      // Backend unavailable; use safe defaults
    }
    // Keep serving the last real answer if there is one (the defaults would
    // misroute a multi-tenant deployment); otherwise the defaults. Either way,
    // try again shortly.
    const data =
      _instanceCache && !_instanceCache.data.fallback ? _instanceCache.data : FALLBACK_INSTANCE_INFO
    _instanceCache = { data, ts: Date.now() - INSTANCE_CACHE_TTL + INSTANCE_RETRY_AFTER }
    return data
  })().finally(() => {
    _instanceFetch = null
  })
  return _instanceFetch
}

export async function getInstanceInfo(): Promise<InstanceInfo> {
  const cached = _instanceCache
  if (cached && Date.now() - cached.ts < INSTANCE_CACHE_TTL) {
    return cached.data
  }
  if (cached && !cached.data.fallback) {
    // Stale but real: answer now, refresh in the background.
    void fetchInstanceInfo()
    return cached.data
  }
  // Nothing real yet (first request, or the backend was down): wait for it.
  return fetchInstanceInfo()
}

// =============================================================================
// Tenant resolution
// =============================================================================

/** The parts of a request the tenant lookups read. */
export interface TenantRequest {
  host: string | null
  cookie: (name: string) => string | undefined
}

/**
 * Resolve the active tenant for this request.
 *
 * In `single` tenancy this is unconditionally the default org: no EE code
 * loaded, no custom-domain lookup, no subdomain extraction. In `multi`
 * tenancy we delegate to the EE resolver via dynamic import; if the import
 * or resolver throws (e.g. EE folder removed at deploy time), we log and
 * fall back to the default org so the site stays up.
 */
export async function resolveTenant(req: TenantRequest, instance: InstanceInfo): Promise<ResolvedTenant> {
  if (instance.tenancy === 'single') {
    return { slug: instance.default_org_slug, source: 'default' }
  }

  try {
    const mod = await import('@ee/services/tenancy/resolveMulti.middleware')
    // The EE resolver reads only the Host header and the LH_org cookie.
    const requestLike = {
      headers: { get: (name: string) => (name.toLowerCase() === 'host' ? req.host : null) },
      cookies: { get: (name: string) => { const value = req.cookie(name); return value === undefined ? undefined : { value } } },
    }
    return await mod.resolveMultiFromRequest(requestLike as never, instance)
  } catch (err) {
    // A custom domain whose org lookup failed: never guess another org for it.
    if (isTenantUnavailable(err)) throw err
    console.warn('[routing] EE multi-tenant resolver unavailable; falling back to default org', err)
    return { slug: instance.default_org_slug, source: 'default' }
  }
}

/** The EE resolver's TenantUnavailableError (matched by name: EE is optional). */
export function isTenantUnavailable(err: unknown): boolean {
  return (err as { name?: string } | null)?.name === 'TenantUnavailableError'
}

/**
 * In `multi` tenancy, ask the EE module whether this Host is a custom domain
 * (used by the `/redirect_from_auth` handler). Always false in `single`.
 */
export async function hostIsCustomDomain(host: string | null, instance: InstanceInfo): Promise<boolean> {
  if (instance.tenancy === 'single' || !host) return false
  try {
    const mod = await import('@ee/services/tenancy/resolveMulti.middleware')
    return mod.isCustomDomain(host, instance.frontend_domain)
  } catch {
    return false
  }
}

/**
 * Detect the Backoffice subdomain, admin.{domain} (multi tenancy only). In
 * single mode there is no such subdomain; operators use the /backoffice path.
 */
export async function isAdminSubdomain(host: string | null, instance: InstanceInfo): Promise<boolean> {
  if (instance.tenancy === 'single' || !host) return false
  try {
    const mod = await import('@ee/services/tenancy/resolveMulti.middleware')
    return mod.extractOrgSubdomain(host, instance.frontend_domain) === 'admin'
      // The EE helper filters out reserved subdomains; check raw too:
      || host.split(':')[0] === `admin.${instance.frontend_domain.split(':')[0]}`
      || host.startsWith('admin.')
  } catch {
    return host.startsWith('admin.')
  }
}

// =============================================================================
// Cookies and forwarded headers
// =============================================================================

/**
 * Compute the cookie `domain` attribute given the current tenant.
 * - single tenancy → '' (host-only cookie)
 * - multi tenancy + custom domain → '' (host-only cookie)
 * - multi tenancy + apex/subdomain → '.{top_domain}' (cross-subdomain auth)
 * - localhost in either mode → '' (browsers refuse `Domain=.localhost`)
 */
export function cookieDomainFor(instance: InstanceInfo, customDomain?: string): string {
  if (instance.tenancy === 'single') return ''
  if (customDomain) return ''
  if (instance.top_domain === 'localhost') return ''
  return `.${instance.top_domain}`
}

/** A cookie the router should set on the response. */
export interface CookieToSet {
  name: string
  value: string
  domain?: string
}

/**
 * Org and instance cookies for a response. Host-only cookies are left out when
 * the browser already holds the value, which keeps a row of Set-Cookie headers
 * off nearly every response. Domain-scoped ones are always sent: a matching
 * value in the request could come from a cookie with a different scope.
 */
export function routingCookies(
  req: Pick<TenantRequest, 'cookie'>,
  instance: InstanceInfo,
  opts: { org?: ResolvedTenant; instance?: boolean },
): { cookies: CookieToSet[]; customDomainHeader?: string } {
  const cookies: CookieToSet[] = []
  const hostCookie = (name: string, value: string) => {
    if (req.cookie(name) === value) return
    cookies.push({ name, value })
  }
  let customDomainHeader: string | undefined
  if (opts.org) {
    const domain = cookieDomainFor(instance, opts.org.customDomain)
    if (domain) cookies.push({ name: 'LH_org', value: opts.org.slug, domain })
    else hostCookie('LH_org', opts.org.slug)
    if (opts.org.customDomain) {
      hostCookie('LH_custom_domain', opts.org.customDomain)
      customDomainHeader = opts.org.customDomain
    }
  }
  if (opts.instance) {
    hostCookie('LH_tenancy', instance.tenancy)
    hostCookie('LH_default_org', instance.default_org_slug)
    hostCookie('LH_frontend_domain', instance.frontend_domain)
    hostCookie('LH_top_domain', instance.top_domain)
    hostCookie('LH_mode', instance.mode)
  }
  return { cookies, customDomainHeader }
}

/**
 * Tenancy context for downstream code on THIS request. Cookies set in the
 * response only arrive on the *next* request, so server-side helpers read
 * these x-lh-* headers instead. Incoming x-lh-* headers are dropped first:
 * downstream code trusts them as the router's own resolution.
 */
export function tenantRequestHeaders(
  incoming: Headers,
  resolved: ResolvedTenant,
  instance: InstanceInfo,
): Headers {
  const headers = new Headers(incoming)
  for (const name of [...headers.keys()]) {
    if (name.startsWith('x-lh-')) headers.delete(name)
  }
  headers.set('x-lh-tenancy', instance.tenancy)
  headers.set('x-lh-org', resolved.slug)
  headers.set('x-lh-top-domain', instance.top_domain)
  headers.set('x-lh-frontend-domain', instance.frontend_domain)
  headers.set('x-lh-mode', instance.mode)
  if (resolved.customDomain) {
    headers.set('x-lh-custom-domain', resolved.customDomain)
  }
  // The fallback's 'single' is a guess, not the deployment's tenancy, so
  // anything that relaxes on single tenancy (org scripts) must not trust it.
  if (instance.fallback) {
    headers.set('x-lh-instance-fallback', '1')
  }
  return headers
}
