import { NextRequest, NextResponse } from 'next/server'
import { cookies } from 'next/headers'
import { ACCESS_TOKEN_COOKIE } from '@services/auth/cookies'
import { jwtPurpose } from '@/lib/auth/impersonationToken'
import { ENTER_SKIP_COOKIE, safeNext } from '@/lib/auth/impersonationEntry'
import { BACKEND_URL, forwardHeaders, readJson, setCookie } from '../_lib'

// GET /api/auth/impersonation/enter?org=<slug>&next=<path>
//
// Start (or move) an impersonation for this org with the staff member's own
// session, put it in the cookie and come back to `next`, all in one page
// load. The middleware sends a page here when its impersonation belongs to
// another org; an org page a staff member opens comes here too. The page then
// renders as this org's member from the first byte: nothing to reload, no
// moment where it shows the old org.
//
// A failure comes back to `next` with ?impersonation_error=<code> and a
// one-minute cookie that stops the middleware from sending the page here
// again, so the page can say what went wrong.

const SKIP_SECONDS = 60

export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams
  const slug = (params.get('org') || '').trim().toLowerCase()
  const next = safeNext(params.get('next'))
  if (!slug || !/^[a-z0-9][a-z0-9-]*$/.test(slug)) return back(request, next, 'invalid', null)

  // A link from another site never starts one. The console and the org's
  // own pages are the same site.
  if (request.headers.get('sec-fetch-site') === 'cross-site') return back(request, next, 'cross_site', slug)

  const token = (await cookies()).get(ACCESS_TOKEN_COOKIE)?.value
  if (!token || token.toLowerCase().startsWith('lh_') || jwtPurpose(token) === 'impersonation') {
    return back(request, next, 'signin', slug)
  }

  const orgId = await orgIdOf(slug)
  if (orgId === null) return back(request, next, 'org', slug)

  let res: Response
  try {
    res = await fetch(`${BACKEND_URL}/api/v1/ee/backoffice/impersonations`, {
      method: 'POST',
      headers: { ...forwardHeaders(request, token), 'Content-Type': 'application/json' },
      body: JSON.stringify({ org_id: orgId, return_url: `/backoffice/organizations/${orgId}` }),
      cache: 'no-store',
      signal: AbortSignal.timeout(10_000),
    })
  } catch {
    return back(request, next, 'unavailable', slug)
  }
  const data = await readJson(res)
  if (!res.ok || typeof data?.token !== 'string') {
    const code = typeof data?.detail?.code === 'string' ? data.detail.code.toLowerCase() : String(res.status)
    return back(request, next, code, slug)
  }
  const response = redirect(next)
  // Before setCookie: response.cookies.set rewrites the Set-Cookie list, and
  // setCookie appends the clearing of the cookie's other variant after it.
  response.cookies.set(ENTER_SKIP_COOKIE, '', { path: '/', maxAge: 0 })
  setCookie(response, request, data.token)
  return response
}

async function orgIdOf(slug: string): Promise<number | null> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/v1/orgs/slug/${encodeURIComponent(slug)}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(5000),
    })
    if (!res.ok) return null
    const org = await res.json()
    return typeof org?.id === 'number' ? org.id : null
  } catch {
    return null
  }
}

// A relative Location: the browser resolves it against the URL it is on.
// request.url can name the server's own address (behind the ingress, or a dev
// server on localhost), which would send the visitor off their org's host.
function redirect(path: string): NextResponse {
  return new NextResponse(null, { status: 303, headers: { Location: path, 'Cache-Control': 'no-store' } })
}

function back(request: NextRequest, next: string, code: string, slug: string | null): NextResponse {
  const url = new URL(next, 'http://same.invalid')
  url.searchParams.set('impersonation_error', code.replace(/[^a-z0-9_]/g, '').slice(0, 40) || 'failed')
  // Dot segments are resolved by now ("/.//host" is "//host"): one leading
  // slash, or the browser would read it as another site.
  const response = redirect(`${url.pathname.replace(/^\/+/, '/')}${url.search}`)
  if (slug) {
    response.cookies.set(ENTER_SKIP_COOKIE, slug, {
      path: '/',
      maxAge: SKIP_SECONDS,
      httpOnly: true,
      sameSite: 'lax',
      secure: request.nextUrl.protocol === 'https:',
    })
  }
  return response
}
