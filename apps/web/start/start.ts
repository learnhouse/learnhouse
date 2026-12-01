// Request middleware for the Start app: the same routing decisions as Next's
// proxy.ts (lib/routing/decideRoute + lib/routing/instance), applied to Start's
// Request/Response. Redirects and early responses return here; rewrites become
// the router's internal path (start/router.tsx) with the tenant in request scope.

import { createMiddleware, createStart } from '@tanstack/react-start'
import { decideRoute, type ResolvedTenant } from '../lib/routing/decideRoute'
import {
  getInstanceInfo,
  hostIsCustomDomain,
  isAdminSubdomain,
  isTenantUnavailable,
  resolveTenant,
  routingCookies,
  tenantRequestHeaders,
} from '../lib/routing/instance'
import { landingDecision, threadRedirect } from '../lib/seo/legacyRedirect'
import { healSessionMarker } from '../lib/auth/sessionMarker'
import { getAPIUrl } from '../services/config/config'
import { tenancyStore } from './lib/requestContext'
import RESPONSE_HEADERS from '../lib/http/responseHeaders.json'

const NOINDEX = new RegExp(`^/(${RESPONSE_HEADERS.noindexAreas.join('|')})(/|$)`)

/** The headers next.config.js headers() adds, so both servers answer alike. */
function withAppHeaders(response: Response, pathname: string): Response {
  for (const { key, value } of RESPONSE_HEADERS.security) {
    if (!response.headers.has(key)) response.headers.set(key, value)
  }
  if (NOINDEX.test(pathname)) response.headers.set('X-Robots-Tag', 'noindex, nofollow')
  return response
}

function cookieReader(request: Request) {
  const header = request.headers.get('cookie') ?? ''
  const jar = new Map<string, string>()
  for (const part of header.split(/;\s*/)) {
    const i = part.indexOf('=')
    if (i > 0) jar.set(part.slice(0, i).trim(), decodeURIComponent(part.slice(i + 1).trim()))
  }
  return (name: string) => jar.get(name)
}

function serializeCookie(c: { name: string; value: string; domain?: string; maxAge?: number; httpOnly?: boolean; secure?: boolean; sameSite?: string }) {
  let out = `${c.name}=${encodeURIComponent(c.value)}; Path=/`
  if (c.domain) out += `; Domain=${c.domain}`
  if (c.maxAge !== undefined) out += `; Max-Age=${c.maxAge}`
  if (c.httpOnly) out += '; HttpOnly'
  if (c.secure) out += '; Secure'
  if (c.sameSite) out += `; SameSite=${c.sameSite[0].toUpperCase()}${c.sameSite.slice(1)}`
  return out
}

const BOT_UA = /bot|crawl|spider|slurp|facebookexternalhit|embedly|preview/i

const routingMiddleware = createMiddleware().server(async ({ request, next }) => {
  const url = new URL(request.url)
  // Pod probes: answer without tenancy (no API call), see routes/healthz.ts.
  if (url.pathname === '/healthz') return next()
  // Server functions carry their own context; static assets never reach here.
  if (url.pathname.startsWith('/_serverFn')) {
    const result = await next()
    withAppHeaders(result.response, url.pathname)
    return result
  }

  const cookie = cookieReader(request)
  const host = request.headers.get('host')
  const instance = await getInstanceInfo()
  const isBot = BOT_UA.test(request.headers.get('user-agent') ?? '')
  let tenant: Promise<ResolvedTenant> | null = null

  let decision
  try {
    decision = await decideRoute(
      { url: request.url, pathname: url.pathname, search: url.search, searchParams: url.searchParams, protocol: url.protocol, host, cookie },
      instance,
      {
        resolveTenant: () => (tenant ??= resolveTenant({ host, cookie }, instance)),
        hostIsCustomDomain: (h) => hostIsCustomDomain(h, instance),
        isAdminSubdomain: (h) => isAdminSubdomain(h, instance),
        threadRedirect: (slug, pathname) => threadRedirect(getAPIUrl(), slug, pathname, fetch, Date.now(), { isBot }),
        landingDecision: (slug, pathname) => landingDecision(getAPIUrl(), slug, pathname, { isBot }),
      },
    )
  } catch (err) {
    if (!isTenantUnavailable(err)) throw err
    return new Response('This site is temporarily unavailable. Please try again in a moment.', {
      status: 503,
      headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Retry-After': '10', 'Cache-Control': 'no-store' },
    })
  }

  if (decision.kind === 'respond') {
    return withAppHeaders(new Response(decision.body, { status: decision.status, headers: decision.headers }), url.pathname)
  }
  if (decision.kind === 'redirect') {
    return withAppHeaders(new Response(null, { status: decision.status ?? 307, headers: { Location: decision.url } }), url.pathname)
  }

  const resolved: ResolvedTenant =
    decision.forward?.kind === 'tenant'
      ? decision.forward.tenant
      : (decision.orgCookies ?? (await (tenant ?? resolveTenant({ host, cookie }, instance))))
  const store = await tenancyStore()
  const result = await store.run(
    {
      tenant: { slug: resolved.slug, customDomain: resolved.customDomain },
      headers: tenantRequestHeaders(request.headers, resolved, instance),
    },
    () => next(),
  )

  const response = withAppHeaders(result.response, url.pathname)
  for (const [key, value] of Object.entries(decision.headers ?? {})) response.headers.set(key, value)
  if (decision.orgCookies || decision.instanceCookies) {
    const { cookies, customDomainHeader } = routingCookies({ cookie }, instance, {
      org: decision.orgCookies,
      instance: decision.instanceCookies,
    })
    for (const c of cookies) response.headers.append('Set-Cookie', serializeCookie(c))
    if (customDomainHeader) response.headers.set('x-custom-domain', customDomainHeader)
  }
  healSessionMarker(
    { cookies: { get: (name: string) => { const v = cookie(name); return v === undefined ? undefined : { value: v } } }, nextUrl: { protocol: url.protocol } },
    { cookies: { set: (c) => response.headers.append('Set-Cookie', serializeCookie(c)) } },
  )
  return result
})

export const startInstance = createStart(() => ({ requestMiddleware: [routingMiddleware] }))
