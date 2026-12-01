// `next/server` exists only for Next route handlers and proxy.ts. Shared
// modules that import it for types or helpers get these stand-ins in the Start
// build; anything that really needs Next stays out of the Start route tree.

export class NextResponse extends Response {
  static json(body: unknown, init?: ResponseInit) {
    return new Response(JSON.stringify(body), { ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers as Record<string, string>) } })
  }
  static redirect(url: string | URL, status = 307) {
    return new Response(null, { status, headers: { Location: String(url) } })
  }
  static next() { return new Response(null) }
  static rewrite() { return new Response(null) }
}
export type NextRequest = Request & { nextUrl: URL; cookies: { get(name: string): { value: string } | undefined } }
export function userAgent(req: { headers: Headers }) {
  const ua = req.headers.get('user-agent') ?? ''
  return { ua, isBot: /bot|crawl|spider|slurp|facebookexternalhit|embedly|preview/i.test(ua) }
}
export function after(fn: () => unknown) { void Promise.resolve().then(fn) }
export function connection() { return Promise.resolve() }
