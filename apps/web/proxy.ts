import { getAPIUrl } from './services/config/config'
import { NextResponse, userAgent } from 'next/server'
import type { NextRequest } from 'next/server'
import { isThirdPartyRelayPath, withoutCredentialHeaders } from './lib/thirdPartyRelay'
import { landingDecision, threadRedirect } from './lib/seo/legacyRedirect'
import { healSessionMarker } from './lib/auth/sessionMarker'
import { decideRoute, type InstanceInfo, type ResolvedTenant, type RouteDecision } from './lib/routing/decideRoute'
import {
  getInstanceInfo,
  hostIsCustomDomain,
  isAdminSubdomain,
  isTenantUnavailable,
  resolveTenant,
  routingCookies,
  tenantRequestHeaders,
} from './lib/routing/instance'

// Tenancy, instance info and cookie rules live in lib/routing/instance.ts, shared
// with the TanStack Start request middleware (start/start.ts). This file only
// adapts them to Next's request and response objects.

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
     * 8. /lhrel (PostHog reverse proxy; must reach the next.config rewrite
     *    untouched; otherwise the middleware mis-routes it and ingestion 404s.
     *    Named neutrally because filter lists target PostHog's usual /ingest)
     *
     * /lhrel and /monitoring are matched again below on their own, only so
     * the credentials can be stripped before the rewrite forwards them.
     */
    '/((?!api|_next|fonts|umami|lhrel|examples|emails/|embed|monitoring|[\\w-]+\\.\\w+).*)',
    '/lhrel/:path*',
    '/monitoring/:path*',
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
      resolveTenant: () => (tenant ??= resolveTenant({ host, cookie: (name) => req.cookies.get(name)?.value }, instance)),
      hostIsCustomDomain: (h) => hostIsCustomDomain(h, instance),
      isAdminSubdomain: (h) => isAdminSubdomain(h, instance),
      threadRedirect: (slug, pathname) => threadRedirect(getAPIUrl(), slug, pathname, fetch, Date.now(), { isBot: isBot() }),
      landingDecision: (slug, pathname) => landingDecision(getAPIUrl(), slug, pathname, { isBot: isBot() }),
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
    return decision.status
      ? NextResponse.redirect(decision.url, decision.status)
      : NextResponse.redirect(decision.url)
  }

  let init: { request: { headers: Headers } } | undefined
  const forward = decision.forward
  if (forward?.kind === 'tenant') {
    init = { request: { headers: tenantRequestHeaders(req.headers, forward.tenant, instance) } }
  } else if (forward?.kind === 'orgslug') {
    const headers = new Headers(req.headers)
    for (const h of ORGSLUG_HEADERS) headers.delete(h)
    headers.set(forward.name, forward.slug)
    if (forward.seoParams !== undefined) headers.set('X-Seo-Params', forward.seoParams)
    init = { request: { headers } }
  }

  const response = init ? NextResponse.rewrite(decision.url, init) : NextResponse.rewrite(decision.url)
  for (const [key, value] of Object.entries(decision.headers ?? {})) response.headers.set(key, value)
  if (decision.orgCookies || decision.instanceCookies) {
    const { cookies, customDomainHeader } = routingCookies(
      { cookie: (name) => req.cookies.get(name)?.value },
      instance,
      { org: decision.orgCookies, instance: decision.instanceCookies },
    )
    for (const c of cookies) response.cookies.set({ ...c, path: '/' })
    if (customDomainHeader) response.headers.set('x-custom-domain', customDomainHeader)
  }
  return response
}
