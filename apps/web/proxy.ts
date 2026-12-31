import { isPackageContentHost, isPackageContentPath } from '@/lib/packageContent'
import { getAPIUrl } from './services/config/config'
import { NextResponse, userAgent } from 'next/server'
import type { NextRequest } from 'next/server'
import { isThirdPartyRelayPath, withoutCredentialHeaders } from './lib/thirdPartyRelay'
import { isScannerProbe } from './lib/routing/scannerProbe'
import { landingDecision, threadRedirect } from './lib/seo/legacyRedirect'
import { orgMovedTarget } from './lib/routing/orgMoved'
import { healSessionMarker } from './lib/auth/sessionMarker'
import { decideRoute, type InstanceInfo, type ResolvedTenant, type RouteDecision } from './lib/routing/decideRoute'
import { impersonationClaims } from './lib/auth/impersonationToken'
import { ENTER_SKIP_COOKIE, impersonationMoveRedirect } from './lib/auth/impersonationEntry'

// =============================================================================
// Tenancy
// =============================================================================
//
// Three runtime behaviors selected by `instance.tenancy`:
//
//   1. multi (EE-only):   slug.{LEARNHOUSE_DOMAIN} subdomain detection +
//                         per-org custom domains. The detection logic lives in
//                         `@ee/services/tenancy/...` and is dynamic-imported
//                         here, so OSS proxy.ts never references subdomain or
//                         custom-domain helpers directly.
//   2. single (localhost): always serves the default org. Host-only cookies.
//   3. single (VPS):       any domain on a self-hosted VPS. Same as #2: we
//                         trust the incoming Host header.
//
// Modes 2 and 3 share `tenancy === "single"`. The OSS code path returns the
// default org without ever calling subdomain extraction.

// Cached instance info from backend (30-second TTL). Once the cache holds a
// real answer, a stale entry is served immediately while one shared background
// fetch refreshes it, so no request waits on /instance/info after the first.
let _instanceCache: { data: InstanceInfo; ts: number } | null = null
let _instanceFetch: Promise<InstanceInfo> | null = null
const INSTANCE_CACHE_TTL = 30 * 1000
// How long a failed lookup is remembered, so an API outage doesn't make every
// request sit out the 3 s timeout.
const INSTANCE_RETRY_AFTER = 5 * 1000

const FALLBACK_INSTANCE_INFO: InstanceInfo = {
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

async function getInstanceInfo(): Promise<InstanceInfo> {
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
// Resolver
// =============================================================================

/**
 * Resolve the active tenant for this request.
 *
 * In `single` tenancy this is unconditionally the default org: no EE code
 * loaded, no custom-domain lookup, no subdomain extraction. In `multi`
 * tenancy we delegate to the EE resolver via dynamic import; if the import
 * or resolver throws (e.g. EE folder removed at deploy time), we log and
 * fall back to the default org so the site stays up.
 */
async function resolveTenant(req: NextRequest, instance: InstanceInfo): Promise<ResolvedTenant> {
  if (instance.tenancy === 'single') {
    return { slug: instance.default_org_slug, source: 'default' }
  }

  try {
    const mod = await import('@ee/services/tenancy/resolveMulti.middleware')
    return await mod.resolveMultiFromRequest(req, instance)
  } catch (err) {
    // A custom domain whose org lookup failed: never guess another org for it.
    if (isTenantUnavailable(err)) throw err
    console.warn('[proxy] EE multi-tenant resolver unavailable; falling back to default org', err)
    return { slug: instance.default_org_slug, source: 'default' }
  }
}

/** The EE resolver's TenantUnavailableError (matched by name: EE is optional). */
function isTenantUnavailable(err: unknown): boolean {
  return (err as { name?: string } | null)?.name === 'TenantUnavailableError'
}

/**
 * In `multi` tenancy, ask the EE module whether this Host is a custom domain
 * (used by the `/redirect_from_auth` handler). Always false in `single`.
 */
async function hostIsCustomDomain(host: string | null, instance: InstanceInfo): Promise<boolean> {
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
async function isAdminSubdomain(host: string | null, instance: InstanceInfo): Promise<boolean> {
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
// Cookies
// =============================================================================

/**
 * Compute the cookie `domain` attribute given the current tenant.
 * - single tenancy → '' (host-only cookie)
 * - multi tenancy + custom domain → '' (host-only cookie)
 * - multi tenancy + apex/subdomain → '.{top_domain}' (cross-subdomain auth)
 * - localhost in either mode → '' (browsers refuse `Domain=.localhost`)
 */
function cookieDomainFor(instance: InstanceInfo, customDomain?: string): string {
  if (instance.tenancy === 'single') return ''
  if (customDomain) return ''
  if (instance.top_domain === 'localhost') return ''
  return `.${instance.top_domain}`
}

// Host-only cookies are only (re)sent when the browser doesn't already hold
// the value, which keeps a row of Set-Cookie headers off nearly every response.
// Domain-scoped ones are always sent: a matching value in the request could
// come from a cookie with a different scope.
function setHostCookie(
  req: NextRequest,
  response: NextResponse,
  name: string,
  value: string,
) {
  if (req.cookies.get(name)?.value === value) return
  response.cookies.set({ name, value, path: '/' })
}

function setOrgCookies(
  req: NextRequest,
  response: NextResponse,
  resolved: ResolvedTenant,
  instance: InstanceInfo,
) {
  const domain = cookieDomainFor(instance, resolved.customDomain)
  if (domain) {
    response.cookies.set({
      name: 'LH_org',
      value: resolved.slug,
      domain,
      path: '/',
    })
  } else {
    setHostCookie(req, response, 'LH_org', resolved.slug)
  }
  if (resolved.customDomain) {
    setHostCookie(req, response, 'LH_custom_domain', resolved.customDomain)
    response.headers.set('x-custom-domain', resolved.customDomain)
  }
}

function setInstanceCookies(req: NextRequest, response: NextResponse, info: InstanceInfo) {
  setHostCookie(req, response, 'LH_tenancy', info.tenancy)
  setHostCookie(req, response, 'LH_default_org', info.default_org_slug)
  setHostCookie(req, response, 'LH_frontend_domain', info.frontend_domain)
  setHostCookie(req, response, 'LH_top_domain', info.top_domain)
  setHostCookie(req, response, 'LH_mode', info.mode)
  return response
}

/**
 * Build a request-header bag that propagates tenancy context to downstream
 * Server Components on THIS request. Cookies set in the response only become
 * visible to RSC on the *next* request, so server-side helpers like
 * `getCanonicalUrl` can't rely on them on the first cold load. Reading the
 * `x-lh-*` headers via `next/headers` gives them an immediately-available
 * source of truth.
 */
function tenantRequestHeaders(
  req: NextRequest,
  resolved: ResolvedTenant,
  instance: InstanceInfo,
): Headers {
  const headers = new Headers(req.headers)
  // Downstream code trusts x-lh-* as the proxy's own resolution, so a client
  // must not be able to supply any of them (x-lh-custom-domain is only set below
  // when the host really is one).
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

// Org-context headers the per-org metadata route handlers trust. Only the proxy
// may set them; incoming copies are stripped before forwarding.
const ORGSLUG_HEADERS = ['x-feed-orgslug', 'x-sitemap-orgslug', 'x-robots-orgslug', 'x-seo-orgslug', 'x-seo-params']

// =============================================================================
// Middleware
// =============================================================================

export const config = {
  matcher: [
    /*
     * Match all paths except for:
     * 1. /api routes
     * 2. /_next (Next.js internals)
     * 3. /fonts (inside /public)
     * 4. Umami Analytics
     * 5. /examples and /emails (inside /public; /emails holds email images)
     * 6. all root files inside /public (e.g. /favicon.ico)
     * 7. /embed (activity embeds)
     * 8. /lhrel (PostHog relay). Ingestion is a route handler that strips
     *    credentials itself: running the proxy for it made Next buffer every
     *    upload's whole body before forwarding it.
     *
     * /lhrel/static (a GET-only rewrite) and /monitoring (the Sentry tunnel
     * rewrite) are matched again below on their own, only so the credentials
     * can be stripped before the rewrite forwards them.
     */
    '/((?!api|_next|fonts|umami|lhrel|examples|emails/|embed|monitoring|[\\w-]+\\.\\w+).*)',
    '/lhrel/static/:path*',
    '/monitoring/:path*',
    // Scanner probes for server files (/wp-config.php, /site.sql, ...). Root
    // files skip the pattern above, so without this they rendered the 404
    // page; the proxy answers them with a plain 404. Same list as
    // PROBE_EXTENSIONS in lib/routing/scannerProbe.ts.
    '/((?!api/|_next/).*\\.(?:php|php3|php4|php5|php7|phtml|asp|aspx|ashx|jsp|cgi|env|sql|bak|old|orig|swp|config|tfstate|zip|tar|gz|tgz|rar|7z))',
    '/sitemap.xml',
    '/robots.txt',
    // Per-org feeds, llms.txt, manifest, IndexNow key, Markdown home (see lib/seo/publicRoutes).
    '/(feed\\.xml|feed\\.atom|feed\\.json|rss\\.xml|llms\\.txt|llms-full\\.txt|manifest\\.webmanifest|index\\.md)',
    '/:indexnow([A-Za-z0-9-]{8,64})\\.txt',
    '/payments/stripe/connect/oauth',
    '/podcast/:path*/feed',
    '/course/:path*/updates/feed',
  ],
}

export default async function proxy(req: NextRequest) {
  // The package content origin (see lib/packageContent) only serves the
  // player shell; the shell itself is never served on the app's own hosts.
  const onContentHost = isPackageContentHost(req.headers.get('host'))
  if (onContentHost || req.nextUrl.pathname === '/package-player') {
    if (onContentHost && isPackageContentPath(req.nextUrl.pathname)) return NextResponse.next()
    return new NextResponse('Not found', { status: 404, headers: { 'Cache-Control': 'no-store' } })
  }

  let response: Awaited<ReturnType<typeof route>>
  try {
    response = await route(req)
  } catch (err) {
    if (!isTenantUnavailable(err)) throw err
    // Custom domain lookup timed out / failed with nothing cached: ask the
    // visitor (and crawlers) to retry rather than serving the wrong org.
    return new NextResponse('This site is temporarily unavailable. Please try again in a moment.', {
      status: 503,
      headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Retry-After': '10', 'Cache-Control': 'no-store' },
    })
  }
  // Signed in for the server but not for the client: give the client its
  // marker back so it restores the session (see lib/auth/sessionMarker).
  if (response && !isThirdPartyRelayPath(req.nextUrl.pathname)) healSessionMarker(req, response)
  return response
}

async function route(req: NextRequest) {
  // PostHog / Sentry relays: these are external rewrites that would otherwise
  // hand the browser's session cookies to a third party. Drop credentials and
  // let the rewrite run; no tenancy routing applies to them.
  if (isThirdPartyRelayPath(req.nextUrl.pathname)) {
    return NextResponse.next({ request: { headers: withoutCredentialHeaders(req.headers) } })
  }
  // /.env, /wp-config.php and the like: a plain 404 without tenant lookups or
  // a page render (see lib/routing/scannerProbe).
  if (isScannerProbe(req.nextUrl.pathname)) {
    return new NextResponse('Not Found', {
      status: 404,
      headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' },
    })
  }

  const instance = await getInstanceInfo()
  const host = req.headers.get('host')
  const isBot = () => userAgent(req).isBot
  // One tenant lookup per request, however many branches ask for it.
  let tenant: Promise<ResolvedTenant> | null = null

  const decision = await decideRoute(
    {
      url: req.url,
      pathname: req.nextUrl.pathname,
      search: req.nextUrl.search,
      searchParams: req.nextUrl.searchParams,
      protocol: req.nextUrl.protocol,
      host,
      cookie: (name) => req.cookies.get(name)?.value,
    },
    instance,
    {
      resolveTenant: () => (tenant ??= resolveTenant(req, instance)),
      hostIsCustomDomain: (h) => hostIsCustomDomain(h, instance),
      isAdminSubdomain: (h) => isAdminSubdomain(h, instance),
      threadRedirect: (slug, pathname) => threadRedirect(getAPIUrl(), slug, pathname, fetch, Date.now(), { isBot: isBot() }),
      landingDecision: (slug, pathname) => landingDecision(getAPIUrl(), slug, pathname, { isBot: isBot() }),
      orgMoved: (slug) => orgMovedTarget(getAPIUrl(), slug),
    },
  )
  return applyDecision(req, decision, instance)
}

/** Turn a routing decision into the NextResponse proxy.ts returns. */
function applyDecision(req: NextRequest, decision: RouteDecision, instance: InstanceInfo) {
  if (decision.kind === 'respond') {
    return new NextResponse(decision.body, { status: decision.status, headers: decision.headers })
  }
  if (decision.kind === 'redirect') {
    const response = decision.status
      ? NextResponse.redirect(decision.url, decision.status)
      : NextResponse.redirect(decision.url)
    for (const [key, value] of Object.entries(decision.headers ?? {})) response.headers.set(key, value)
    return response
  }

  // Staff opening another org's page while impersonating: move the session
  // to this org before the page renders, so it never shows the old one.
  const move = decision.orgCookies ? impersonationMove(req, decision.orgCookies.slug) : null
  if (move) {
    // The entry route picks the impersonation cookie's domain from these
    // cookies. On a host this browser never opened they don't exist yet, and
    // the route would then write a host-only cookie.
    const response = NextResponse.redirect(new URL(move, req.url))
    setOrgCookies(req, response, decision.orgCookies!, instance)
    setInstanceCookies(req, response, instance)
    return response
  }

  let init: { request: { headers: Headers } } | undefined
  const forward = decision.forward
  if (forward?.kind === 'tenant') {
    init = { request: { headers: tenantRequestHeaders(req, forward.tenant, instance) } }
  } else if (forward?.kind === 'orgslug') {
    const headers = new Headers(req.headers)
    for (const h of ORGSLUG_HEADERS) headers.delete(h)
    headers.set(forward.name, forward.slug)
    if (forward.seoParams !== undefined) headers.set('X-Seo-Params', forward.seoParams)
    init = { request: { headers } }
  }

  const response = init ? NextResponse.rewrite(decision.url, init) : NextResponse.rewrite(decision.url)
  for (const [key, value] of Object.entries(decision.headers ?? {})) response.headers.set(key, value)
  if (decision.orgCookies) setOrgCookies(req, response, decision.orgCookies, instance)
  if (decision.instanceCookies) setInstanceCookies(req, response, instance)
  return response
}

function impersonationMove(req: NextRequest, pageSlug: string | null | undefined): string | null {
  const token = req.cookies.get('LH_imp')?.value
  if (!token) return null
  return impersonationMoveRedirect({
    pageSlug: pageSlug || null,
    pathname: req.nextUrl.pathname,
    search: req.nextUrl.search,
    method: req.method,
    dest: req.headers.get('sec-fetch-dest'),
    mode: req.headers.get('sec-fetch-mode'),
    rsc: req.headers.has('rsc') || req.headers.has('next-router-prefetch') || req.nextUrl.searchParams.has('_rsc'),
    claims: impersonationClaims(token),
    skipSlug: req.cookies.get(ENTER_SKIP_COOKIE)?.value || null,
  })
}
