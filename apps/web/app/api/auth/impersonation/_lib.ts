import { NextRequest, NextResponse } from 'next/server'
import { getServerBackendUrl } from '@services/config/config'
import { IMPERSONATION_COOKIE, getCookieOptions, getDomainFromRequest } from '@services/auth/cookies'
import { isLocalhost } from '@services/utils/ts/hostUtils'
import { signedClientAddress } from '@/lib/auth/clientAddress'
import { impersonationCookieMaxAge } from '@/lib/auth/impersonationToken'

// Shared by the impersonation route handlers (files prefixed with `_` are
// never routes).

export const BACKEND_URL = getServerBackendUrl('http://localhost:1338')

function requestHosts(request: NextRequest): string[] {
  return [request.headers.get('x-forwarded-host'), request.headers.get('host')]
    .map((h) => (h || '').split(',')[0].trim().toLowerCase())
    .filter(Boolean)
}

export function isCrossSite(request: NextRequest): boolean {
  const origin = request.headers.get('origin')
  if (origin) {
    let host = ''
    try {
      host = new URL(origin).host.toLowerCase()
    } catch {
      /* "null" or malformed */
    }
    return !host || !requestHosts(request).includes(host)
  }
  const site = request.headers.get('sec-fetch-site')
  return site !== null && site !== 'same-origin' && site !== 'none'
}

export function forwardHeaders(request: NextRequest, token: string): Record<string, string> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
    ...signedClientAddress(request.headers),
  }
  for (const name of ['x-forwarded-for', 'x-real-ip', 'user-agent']) {
    const value = request.headers.get(name)
    if (value) headers[name] = value
  }
  return headers
}

export function clearCookie(response: NextResponse, request: NextRequest) {
  const secure = request.nextUrl.protocol === 'https:' ? '; Secure' : ''
  const base = `${IMPERSONATION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax${secure}`
  response.headers.append('Set-Cookie', base)
  const host = request.headers.get('host') || ''
  const { topDomain } = getDomainFromRequest(request)
  if (!isLocalhost(host) && topDomain && topDomain !== 'localhost') {
    response.headers.append('Set-Cookie', `${base}; Domain=.${topDomain}`)
  }
}

export async function readJson(res: Response): Promise<any> {
  try {
    return await res.json()
  } catch {
    return {}
  }
}


/** Keep a freshly issued impersonation token in its httpOnly cookie. */
export function setCookie(response: NextResponse, request: NextRequest, token: string) {
  // The cookie lasts exactly as long as the token, which runs to the session's
  // stored cap (idle limits are the API's, checked on every request).
  const options = getCookieOptions(request)
  response.cookies.set(IMPERSONATION_COOKIE, token, { ...options, maxAge: impersonationCookieMaxAge(token) })
  // Exactly one LH_imp: drop the other variant (host-only next to a
  // subdomain-wide one, or the reverse). Left behind, it would keep serving
  // an older session on the hosts that still see it. Appended after the set
  // on purpose: response.cookies rewrites the Set-Cookie list on every set.
  const secure = request.nextUrl.protocol === 'https:' ? '; Secure' : ''
  const base = `${IMPERSONATION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax${secure}`
  if (options.domain) {
    response.headers.append('Set-Cookie', base)
  } else if (request.cookies.get('LH_tenancy')?.value === 'single') {
    // Only on a single-org deployment. A host-only cookie in multi mode (an
    // org's own domain, or tenancy not known yet) sits next to the shared one
    // that every other org tab runs on: clearing that would end their session.
    const host = request.headers.get('host') || ''
    const { topDomain } = getDomainFromRequest(request)
    if (!isLocalhost(host) && topDomain && topDomain !== 'localhost') {
      response.headers.append('Set-Cookie', `${base}; Domain=.${topDomain}`)
    }
  }
}
