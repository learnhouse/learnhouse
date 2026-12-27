// Where a request goes: the routing decisions behind proxy.ts, with no Next.js
// imports. proxy.ts gathers the inputs, calls decideRoute(), and turns the
// returned decision into a NextResponse. Keeping the decisions free of the
// framework makes them testable on their own and portable to another router.

import { isLocalhost } from '../../services/utils/ts/hostUtils'
import { seoRouteFor } from '../seo/publicRoutes'
import { LICENSE_LOCKED_PATH, LICENSE_LOCKED_STATUS, licenseLockAction } from '../license/lock'

export interface InstanceInfo {
  multi_org_enabled: boolean
  default_org_slug: string
  mode: 'saas' | 'oss' | 'ee'
  tenancy: 'multi' | 'single'
  frontend_domain: string
  top_domain: string
  // Self-hosted EE whose license lapsed with on_lapse=lock (see lib/license/lock).
  license_locked?: boolean
  // Set when the backend couldn't be reached and the defaults below stand in.
  fallback?: true
}

export interface ResolvedTenant {
  slug: string
  customDomain?: string
  source: 'custom-domain' | 'subdomain' | 'cookie' | 'default'
}

/* eslint-disable no-unused-vars -- parameter names in function types document the API */
/** What decideRoute needs to know about the request. */
export interface RouteRequest {
  /** Absolute request URL, as Next.js sees it. */
  url: string
  pathname: string
  /** Query string including the leading `?`, or ''. */
  search: string
  searchParams: URLSearchParams
  /** `https:` / `http:` */
  protocol: string
  /** The Host header, or null. */
  host: string | null
  cookie: (name: string) => string | undefined
}

/** Lookups that need EE code, the network or the full request. */
export interface RouteDeps {
  resolveTenant: () => Promise<ResolvedTenant>
  hostIsCustomDomain: (host: string | null) => Promise<boolean>
  isAdminSubdomain: (host: string | null) => Promise<boolean>
  /** Legacy uuid thread URL → readable one, or null. */
  threadRedirect: (slug: string, pathname: string) => Promise<string | null>
  /** Slug/uuid redirects and real 404s for resource URLs. */
  landingDecision: (
    slug: string,
    pathname: string,
  ) => Promise<{ redirect: string } | { notFound: true } | null | undefined>
  /** The current slug of the org that used to be at this one, or null. */
  orgMoved?: (slug: string) => Promise<string | null>
}

/* eslint-enable no-unused-vars */

/** Request headers the destination receives. */
export type ForwardHeaders =
  | { kind: 'tenant'; tenant: ResolvedTenant }
  | { kind: 'orgslug'; name: string; slug: string; seoParams?: string }

export type RouteDecision =
  | { kind: 'redirect'; url: string; status?: 301 | 307 | 308; headers?: Record<string, string> }
  | {
      kind: 'rewrite'
      url: string
      forward?: ForwardHeaders
      instanceCookies?: boolean
      orgCookies?: ResolvedTenant
      headers?: Record<string, string>
    }
  | { kind: 'respond'; status: number; body: string; headers: Record<string, string> }

/** LearnHouse Backoffice (the platform console) lives under /backoffice. */
export function isBackofficePath(pathname: string): boolean {
  return pathname === '/backoffice' || pathname.startsWith('/backoffice/')
}

/** The rest of a pre-rename /admin console path ('' for /admin itself), or null. */
export function legacyBackofficeRest(pathname: string): string | null {
  if (pathname === '/admin') return ''
  if (pathname.startsWith('/admin/')) return pathname.slice('/admin'.length)
  return null
}

function abs(path: string, base: string): string {
  const origin = new URL(base).origin
  const destination = new URL(path, origin)
  return destination.origin === origin ? destination.toString() : new URL('/', origin).toString()
}

// SEO: canonicalize mixed-case top-level route names (/Login → /login). Scoped
// to KNOWN static routes only so it never lowercases data-bearing segments
// (org slugs, course/activity UUIDs, media paths).
const CANONICAL_LOWER = new Set([
  '/login', '/signup', '/forgot', '/reset', '/verify-email',
  '/home', '/billing', '/new', '/account', '/organizations', '/subscriptions', '/aws-marketplace',
])

const HUB_ROOT_PATHS = ['/home', '/organizations', '/account', '/billing', '/subscriptions', '/new', '/aws-marketplace']
const AUTH_PATHS = ['/login', '/signup', '/reset', '/forgot', '/verify-email']

/** Sign-in callbacks and the AI apps' consent screens: org-less by design. */
function isAuthCallback(pathname: string): boolean {
  return (
    pathname.startsWith('/auth/sso/') ||
    pathname.startsWith('/auth/callback/') ||
    pathname.startsWith('/auth/token-exchange') ||
    // Consent screen for AI apps connecting over MCP: the member picks the
    // organization on the page.
    pathname === '/oauth/consent' ||
    // Where a member approves a sensitive action an AI app asked for.
    pathname === '/oauth/approve'
  )
}

const isStripeCallback = (pathname: string) => pathname.startsWith('/payments/stripe/connect/oauth')
const isHealthCheck = (pathname: string) => pathname.startsWith('/health')

export async function decideRoute(
  req: RouteRequest,
  instance: InstanceInfo,
  deps: RouteDeps,
): Promise<RouteDecision> {
  const { pathname, search, host: fullhost } = req

  if (pathname !== pathname.toLowerCase() && CANONICAL_LOWER.has(pathname.toLowerCase())) {
    return { kind: 'redirect', url: abs(`${pathname.toLowerCase()}${search}`, req.url), status: 308 }
  }

  // -------------------------------------------------------------------------
  // 0. License lock (self-hosted EE). Every page but the login page becomes
  //    the lock screen. Rides the cached /instance/info, so it costs nothing
  //    per request; the fallback (backend down) never locks.
  // -------------------------------------------------------------------------
  if (instance.license_locked === true) {
    const action = licenseLockAction(pathname)
    if (action === 'status') {
      return {
        kind: 'respond',
        status: LICENSE_LOCKED_STATUS,
        body: 'license_locked',
        headers: { 'Cache-Control': 'no-store', 'Content-Type': 'text/plain; charset=utf-8' },
      }
    }
    if (action === 'page') {
      return {
        kind: 'rewrite',
        url: abs(LICENSE_LOCKED_PATH, req.url),
        headers: { 'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex' },
        instanceCookies: true,
      }
    }
  }

  // -------------------------------------------------------------------------
  // 1. Backoffice subdomain (admin.{domain}, multi only) → rewrite to the
  //    /backoffice route group. Idempotent: internal nav uses /backoffice/...
  //    so it works in both subdomain and path mode; don't double-prefix.
  //    Pre-rename /admin/... links on the subdomain land on the same page.
  // -------------------------------------------------------------------------
  if (await deps.isAdminSubdomain(fullhost)) {
    const target = isBackofficePath(pathname) ? pathname : `/backoffice${legacyBackofficeRest(pathname) ?? pathname}`
    return { kind: 'rewrite', url: abs(`${target}${search}`, req.url), instanceCookies: true }
  }

  // -------------------------------------------------------------------------
  // 1b. Backoffice path: direct /backoffice access works in any tenancy mode.
  //     In single mode this is the only way to reach LearnHouse Backoffice;
  //     in multi mode it's an alternative to the admin.{domain} subdomain.
  //     The old /admin path redirects so bookmarks keep working.
  // -------------------------------------------------------------------------
  const legacyRest = legacyBackofficeRest(pathname)
  if (legacyRest !== null) {
    return { kind: 'redirect', url: abs(`/backoffice${legacyRest}${search}`, req.url), status: 308 }
  }
  if (isBackofficePath(pathname)) {
    return { kind: 'rewrite', url: abs(`${pathname}${search}`, req.url), instanceCookies: true }
  }

  // -------------------------------------------------------------------------
  // 1c. Legacy /dashboard/* → hub redirects
  //
  //    The old platform (learnhouse.app) used /dashboard/{slug}/plan, /dashboard/
  //    new, /dashboard/account, etc. Those paths do NOT exist on .io and would
  //    404. Old bookmarks, emails, and (critically) URLs Stripe has already
  //    stored on live checkout sessions can still point here, so permanently map
  //    them onto the hub instead of dead-ending. SaaS/multi only.
  // -------------------------------------------------------------------------
  if (instance.tenancy === 'multi' && pathname.startsWith('/dashboard')) {
    let dest = '/home'
    const planMatch = pathname.match(/^\/dashboard\/([^/]+)\/plan\/?$/)
    if (planMatch && planMatch[1] !== 'new') {
      dest = `/billing?org=${planMatch[1]}`
    } else if (pathname === '/dashboard/new' || pathname.startsWith('/dashboard/new/')) {
      dest = '/new'
    } else if (pathname === '/dashboard/subscriptions') {
      dest = '/subscriptions'
    } else if (pathname === '/dashboard/account' || pathname.startsWith('/dashboard/account/')) {
      dest = '/account'
    }
    // Preserve query markers (checkout=cancelled, session_id, …). /billing?org=
    // already carries a query, so merge with & in that case.
    const extraQuery = search ? (dest.includes('?') ? `&${search.slice(1)}` : search) : ''
    return { kind: 'redirect', url: abs(`${dest}${extraQuery}`, req.url), status: 308 }
  }

  // -------------------------------------------------------------------------
  // 2. Standard out-of-org paths (root hub)
  //
  //    These render at the apex/root and must NEVER fall into the tenant
  //    catch-all (which would rewrite them to /orgs/{slug}/...). `/home` is the
  //    org picker in multi tenancy (single tenancy redirects it to `/`). The
  //    rest form the central account + org-management hub (create / upgrade /
  //    delete an org, billing, account) and only exist in `multi` tenancy
  //    (SaaS); the (hub) route-group layout additionally enforces SaaS gating.
  // -------------------------------------------------------------------------
  // A single-tenancy instance serves exactly one org at `/`, and every card on
  // the picker links back there, so the picker is a dead step. Every sign-in,
  // signup and verify path defaults to /home; send them all to the org instead.
  if (instance.tenancy === 'single' && pathname === '/home') {
    return { kind: 'redirect', url: abs(`/${search}`, req.url) }
  }

  // app.{domain} is the platform's own address, not a school: there is no
  // "app" org, so its root and /home would resolve to a 404 (and /home on an
  // org host bounces to /). People still type it, so send them to the hub on
  // the apex: the picker when signed in, the login page otherwise.
  if (instance.tenancy === 'multi' && (pathname === '/' || pathname === '/home' || pathname === '/home/')) {
    const apexHost = instance.frontend_domain.split(':')[0].toLowerCase()
    const host = (fullhost || '').split(':')[0].toLowerCase()
    if (host === `app.${apexHost}`) {
      const dest = req.cookie('LH_session') ? '/home' : '/login'
      return { kind: 'redirect', url: abs(`${dest}${search}`, `${req.protocol}//${instance.frontend_domain}`) }
    }
  }

  const isHubRoot = HUB_ROOT_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`))
  if (pathname === '/home' || (instance.tenancy === 'multi' && isHubRoot)) {
    let onOrgHost = false
    let sharesApexSession = false
    if (instance.tenancy === 'multi') {
      const resolved = await deps.resolveTenant()
      onOrgHost = resolved.source === 'subdomain' || resolved.source === 'custom-domain'
      // Same rule as the cookie domain: only a real subdomain shares the apex's
      // session cookie (custom domains and *.localhost are host-only).
      sharesApexSession = resolved.source === 'subdomain' && instance.top_domain !== 'localhost'
    }
    const isAccount = pathname === '/account' || pathname.startsWith('/account/')
    // The hub belongs to the platform, not to a school. Someone who signed up
    // on acme.learnhouse.io (or learn.acme.org) is a member of that school and
    // every auth flow there ends on /home, so on an org host /home is the
    // school's own home page. The rest of the hub moves to the apex where the
    // session follows; elsewhere it keeps rendering on this host as before.
    // `/account/*` is the exception: it also exists as an org-scoped route
    // (/orgs/{slug}/account/[subpage]) and falls through to the catch-all.
    if (onOrgHost && (pathname === '/home' || pathname === '/home/')) {
      return { kind: 'redirect', url: abs(`/${search}`, req.url) }
    }
    if (sharesApexSession && !isAccount) {
      return { kind: 'redirect', url: abs(`${pathname}${search}`, `${req.protocol}//${instance.frontend_domain}`) }
    }
    if (!onOrgHost || !isAccount) {
      return { kind: 'rewrite', url: abs(`${pathname}${search}`, req.url), instanceCookies: true }
    }
    // account on an org host → fall through to the tenant-scoped rewrite below.
  }

  // -------------------------------------------------------------------------
  // 2b. Former org addresses. The old subdomain redirects to the current one,
  //     path and query kept (emailed links carry tokens), whatever the page:
  //     invitations, password resets, editors and feeds too. Callbacks finish
  //     on the host they started on. Not permanent and never stored: an org may
  //     take an old address back, and a browser holding the earlier redirect
  //     would then bounce between the two.
  //     On a custom domain or a cookie-picked org there is no address to move
  //     to, so the page is served under the current slug (resolveTenant) while
  //     the domain cache catches up.
  // -------------------------------------------------------------------------
  let currentTenant: Promise<ResolvedTenant> | null = null
  const resolveTenant = () =>
    (currentTenant ??= (async () => {
      const resolved = await deps.resolveTenant()
      if (!deps.orgMoved || resolved.source === 'default') return resolved
      const movedTo = await deps.orgMoved(resolved.slug)
      return movedTo ? { ...resolved, slug: movedTo } : resolved
    })())
  const staysOnThisHost =
    isAuthCallback(pathname) || isStripeCallback(pathname) || isHealthCheck(pathname) || pathname === '/redirect_from_auth'
  // Custom domains are left out: they need a domain lookup, which pages that
  // don't use the tenant (editors, boards) should not wait for.
  if (deps.orgMoved && !staysOnThisHost && !(await deps.hostIsCustomDomain(fullhost))) {
    const [asked, tenant] = [await deps.resolveTenant(), await resolveTenant()]
    if (tenant.source === 'subdomain' && tenant.slug !== asked.slug) {
      return {
        kind: 'redirect',
        url: `${req.protocol}//${tenant.slug}.${instance.frontend_domain}${pathname}${search}`,
        status: 307,
        headers: { 'Cache-Control': 'no-store' },
      }
    }
  }

  // -------------------------------------------------------------------------
  // 3. Auth pages: resolve tenant for cookie context, rewrite to /auth
  // -------------------------------------------------------------------------
  if (AUTH_PATHS.includes(pathname)) {
    const hasSession = !!req.cookie('LH_session')

    // A logged-in user has no business on /login, so bounce them to the hub (the
    // page itself re-verifies, so this is a best-effort UX shortcut). Not when
    // they arrive with a pending second factor: a sign-in link for another
    // account hands its 2FA step over here, and bouncing would drop it.
    if (pathname === '/login' && hasSession && !req.searchParams.has('mfa_token')) {
      // Single tenancy redirects /home on to / anyway; skip the extra hop.
      return { kind: 'redirect', url: abs(instance.tenancy === 'single' ? '/' : '/home', req.url) }
    }

    const resolved = await resolveTenant()

    // `/signup` is NOT only a signup page: for a signed-in user on an org host
    // it is the JOIN screen (the "Join this organization" banner and every
    // invite link point at it). Bouncing them to /home dropped them on the org
    // picker instead, and silently threw away any ?inviteCode. So only redirect
    // a signed-in visitor when there is genuinely no org to join here: the
    // org-less apex, with no invite code in hand. Signing up on the apex means
    // "I want my own LearnHouse", so they go to create an organization.
    if (pathname === '/signup' && hasSession) {
      const onOrgHost =
        instance.tenancy === 'single' || resolved.source === 'subdomain' || resolved.source === 'custom-domain'
      // An invitation email's personal link (?invite=) is also a join.
      const hasInviteCode = !!req.searchParams.get('inviteCode') || !!req.searchParams.get('invite')
      if (!onOrgHost && !hasInviteCode) {
        // /new is part of the SaaS-only hub; elsewhere the picker is the hub.
        return { kind: 'redirect', url: abs(instance.mode === 'saas' ? '/new' : '/home', req.url) }
      }
    }

    return {
      kind: 'rewrite',
      url: abs(`/auth${pathname}${search}`, req.url),
      forward: { kind: 'tenant', tenant: resolved },
      orgCookies: resolved,
      instanceCookies: true,
    }
  }

  // -------------------------------------------------------------------------
  // 4. Auth callbacks: pass through without org rewrite
  // -------------------------------------------------------------------------
  if (isAuthCallback(pathname)) {
    return { kind: 'rewrite', url: abs(`${pathname}${search}`, req.url), instanceCookies: true }
  }

  // Magic login links are emailed as /auth/magic?token=…, already the internal
  // path, so it needs a pass-through of its own. Without one it fell to the
  // tenant catch-all, was rewritten to /orgs/{slug}/auth/magic, and every
  // emailed link 404'd. Tenant is resolved (unlike the callbacks above) because
  // the page finishes through /redirect_from_auth, which reads the org cookies
  // to know which host to land on.
  if (pathname === '/auth/magic') {
    const resolved = await resolveTenant()
    return {
      kind: 'rewrite',
      url: abs(`${pathname}${search}`, req.url),
      forward: { kind: 'tenant', tenant: resolved },
      orgCookies: resolved,
      instanceCookies: true,
    }
  }

  // -------------------------------------------------------------------------
  // 5. Standalone editors / boards: bypass org rewrite
  // -------------------------------------------------------------------------
  if (pathname.match(/^\/course\/[^/]+\/activity\/[^/]+\/edit$/)) {
    return { kind: 'rewrite', url: abs(`/editor${pathname}`, req.url) }
  }
  if (pathname.startsWith('/board/')) {
    return { kind: 'rewrite', url: abs(pathname + search, req.url), instanceCookies: true }
  }
  if (pathname.startsWith('/editor/playground/')) {
    return { kind: 'rewrite', url: abs(pathname + search, req.url), instanceCookies: true }
  }

  // -------------------------------------------------------------------------
  // 6. Stripe Connect OAuth callback: served as-is on every host, never
  //    rewritten into an org route. The page reads code/state itself.
  // -------------------------------------------------------------------------
  if (isStripeCallback(pathname)) {
    return { kind: 'rewrite', url: abs(pathname + search, req.url) }
  }

  // -------------------------------------------------------------------------
  // 7. Health check
  // -------------------------------------------------------------------------
  if (isHealthCheck(pathname)) {
    return { kind: 'rewrite', url: abs('/api/health', req.url) }
  }

  // -------------------------------------------------------------------------
  // 8. Auth redirect bridge (cross-domain return path)
  // -------------------------------------------------------------------------
  if (pathname === '/redirect_from_auth') {
    const params = new URLSearchParams(req.searchParams)

    const rawNext = params.get('next')
    params.delete('next')

    // Land on the host this request came in on. The LH_custom_domain cookie is
    // readable/settable by script (cookie tossing), so it must not pick the
    // redirect host; the Host header is only used once it's a known custom domain.
    const base = fullhost && (await deps.hostIsCustomDomain(fullhost)) ? `${req.protocol}//${fullhost}` : req.url
    const baseOrigin = new URL(base).origin

    // Every auth flow forwards where the user was headed as ?next. Landing them
    // on "/" instead threw that away, so a deep link that prompted a sign-in
    // always returned to the org picker.
    //
    // Resolve the candidate and compare origins rather than pattern-matching the
    // raw string: this is an open-redirect sink, and a prefix test lets through
    // anything the URL parser later normalises into another origin ("//evil",
    // "/\evil", encoded control characters). Only the path survives.
    let redirectUrl = new URL('/', baseOrigin)
    if (rawNext) {
      try {
        const candidate = new URL(rawNext, baseOrigin)
        if (candidate.origin === baseOrigin) {
          redirectUrl = candidate
        }
      } catch {
        // Unparseable; fall back to the root.
      }
    }

    const remaining = params.toString()
    if (remaining) {
      redirectUrl.search = redirectUrl.search ? `${redirectUrl.search}&${remaining}` : remaining
    }
    return { kind: 'redirect', url: redirectUrl.toString() }
  }

  // -------------------------------------------------------------------------
  // 9. Per-org metadata endpoints (sitemap, robots, podcast + course feeds)
  // -------------------------------------------------------------------------
  // The route handlers read the org from a REQUEST header. Any client-sent copy
  // is dropped first so only the resolved tenant counts.
  // Podcast feeds moved to the shared feed handler (seoRouteFor, below).
  if (pathname.match(/^\/course\/([^/]+)\/updates\/feed$/)) {
    const resolved = await resolveTenant()
    return {
      kind: 'rewrite',
      url: abs(`/api${pathname}`, req.url),
      forward: { kind: 'orgslug', name: 'X-Feed-Orgslug', slug: resolved.slug },
    }
  }
  if (pathname.startsWith('/sitemap.xml')) {
    const resolved = await resolveTenant()
    return {
      kind: 'rewrite',
      url: abs(`/api/sitemap${search}`, req.url),
      forward: { kind: 'orgslug', name: 'X-Sitemap-Orgslug', slug: resolved.slug },
    }
  }
  // Feeds (RSS/Atom/JSON), llms.txt, Markdown alternates, manifest, IndexNow key.
  const seoRoute = seoRouteFor(pathname, search)
  if (seoRoute) {
    const resolved = await resolveTenant()
    const target = new URL(seoRoute, req.url)
    // Route handlers see the original URL's query on a rewrite, so the
    // handler's parameters travel in a header only the proxy may set.
    return {
      kind: 'rewrite',
      url: target.toString(),
      forward: { kind: 'orgslug', name: 'X-Seo-Orgslug', slug: resolved.slug, seoParams: target.search.replace(/^\?/, '') },
    }
  }
  if (pathname === '/robots.txt') {
    const resolved = await resolveTenant()
    return {
      kind: 'rewrite',
      url: abs('/api/robots', req.url),
      forward: { kind: 'orgslug', name: 'X-Robots-Orgslug', slug: resolved.slug },
    }
  }

  // -------------------------------------------------------------------------
  // 10. Apex root (multi tenancy only): login-first, then org picker.
  //
  //     The bare apex (learnhouse.io) is NOT org-scoped. An unauthenticated
  //     visitor lands on the login page; once signed in they get the /home org
  //     picker and choose an org, which lives on its own subdomain
  //     ({slug}.learnhouse.io) or custom domain. Org content is ONLY served on
  //     a subdomain/custom domain, never at the apex. We branch on the
  //     non-httpOnly LH_session marker cookie (best-effort; the page itself
  //     re-verifies).
  // -------------------------------------------------------------------------
  if (
    instance.tenancy === 'multi' &&
    pathname === '/' &&
    fullhost &&
    !isLocalhost(fullhost) &&
    !(await deps.hostIsCustomDomain(fullhost))
  ) {
    const resolved = await resolveTenant()
    if (resolved.source === 'default') {
      const target = req.cookie('LH_session') ? `/home${search}` : `/auth/login${search}`
      return {
        kind: 'rewrite',
        url: abs(target, req.url),
        forward: { kind: 'tenant', tenant: resolved },
        orgCookies: resolved,
        instanceCookies: true,
      }
    }
  }

  // -------------------------------------------------------------------------
  // 11. Tenant-scoped rewrite: the catch-all that puts us under /orgs/{slug}
  // -------------------------------------------------------------------------
  const resolved = await resolveTenant()
  // SEO: uuid URLs of resources with a slug (and, for crawlers, old slugs)
  // 308 to the slug URL; crawlers get a real 404 for missing resources.
  // Old uuid thread URLs: 301 to the readable /community/{key}/{id}-{slug}.
  const thread = await deps.threadRedirect(resolved.slug, pathname)
  if (thread) {
    return { kind: 'redirect', url: abs(`${thread}${search}`, req.url), status: 301 }
  }
  const landing = await deps.landingDecision(resolved.slug, pathname)
  if (landing && 'redirect' in landing) {
    return { kind: 'redirect', url: abs(`${landing.redirect}${search}`, req.url), status: 308 }
  }
  if (landing && 'notFound' in landing) {
    // No route matches this path, so Next renders the 404 page with a 404 status.
    return { kind: 'rewrite', url: abs(`/orgs/${resolved.slug}/_missing${pathname}`, req.url) }
  }
  // `${search}` is load-bearing: a rewrite destination built from an absolute
  // path drops the base URL's query, and Next treats the destination's search
  // as the request's. Every other branch above appends it.
  return {
    kind: 'rewrite',
    url: abs(`/orgs/${resolved.slug}${pathname}${search}`, req.url),
    forward: { kind: 'tenant', tenant: resolved },
    orgCookies: resolved,
    instanceCookies: true,
  }
}
