// `next/headers` on the Start request. Server-side helpers (session lookup,
// tenancy headers, org scripts) read the incoming request through it. In the
// browser there is no request: empty values, like a static render.

import { createIsomorphicFn } from '@tanstack/react-start'
import { getRequestHeaders } from '@tanstack/react-start/server'

type Cookie = { name: string; value: string }

function parseCookies(header: string | null): Cookie[] {
  if (!header) return []
  return header.split(/;\s*/).flatMap((part) => {
    const i = part.indexOf('=')
    if (i < 1) return []
    const name = part.slice(0, i).trim()
    let value = part.slice(i + 1).trim()
    try { value = decodeURIComponent(value) } catch { /* keep raw */ }
    return [{ name, value }]
  })
}

// The middleware's copy carries the router's own x-lh-* tenancy headers with any
// client-sent copies dropped (start/start.ts); outside it, the raw request.
const requestHeaders = createIsomorphicFn()
  .server(() => {
    const routed = (globalThis as { __lhStartHeaders?: () => Headers | undefined }).__lhStartHeaders?.()
    return new Headers(routed ?? (getRequestHeaders() as unknown as HeadersInit))
  })
  .client(() => new Headers())

class ReadonlyCookies {
  private list: Cookie[]
  constructor(header: string | null) { this.list = parseCookies(header) }
  get(name: string): Cookie | undefined { return this.list.find((c) => c.name === name) }
  getAll(name?: string): Cookie[] { return name ? this.list.filter((c) => c.name === name) : [...this.list] }
  has(name: string): boolean { return this.list.some((c) => c.name === name) }
  get size(): number { return this.list.length }
  toString(): string { return this.list.map((c) => `${c.name}=${encodeURIComponent(c.value)}`).join('; ') }
  // Writes belong in server functions (setCookie from @tanstack/react-start/server).
  set(): void {}
  delete(): void {}
}

export async function headers(): Promise<Headers> {
  return requestHeaders()
}

export async function cookies(): Promise<ReadonlyCookies> {
  return new ReadonlyCookies(requestHeaders().get('cookie'))
}

export async function draftMode() {
  return { isEnabled: false, enable() {}, disable() {} }
}
