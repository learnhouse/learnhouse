// Local stand-in for the production ingress: paths the Start app serves go to
// it, everything else to Next. Same rule as the Kubernetes HTTPRoute.
//
//   START_URL=http://localhost:3100 NEXT_URL=http://localhost:8080 bun start/scripts/gateway.ts

import { START_PREFIXES, isStartPublicPath } from '../lib/servedPaths'

// Bun runtime global (this script runs under `bun`, not in the app).
declare const Bun: { serve(options: { port: number; fetch(req: Request): Promise<Response> | Response }): unknown }

const port = Number(process.env.PORT ?? 3200)
const start = process.env.START_URL ?? 'http://localhost:3100'
const next = process.env.NEXT_URL ?? 'http://localhost:8080'

Bun.serve({
  port,
  async fetch(req: Request) {
    const url = new URL(req.url)
    const upstream = isStartPublicPath(url.pathname) ? start : next
    const target = new URL(url.pathname + url.search, upstream)
    const headers = new Headers(req.headers)
    headers.set('x-forwarded-host', url.host)
    headers.set('x-forwarded-proto', url.protocol.replace(':', ''))
    // Bun-only fetch options (duplex, decompress) aren't in the DOM types.
    const res = await fetch(target, {
      method: req.method,
      headers,
      body: req.method === 'GET' || req.method === 'HEAD' ? undefined : req.body,
      redirect: 'manual',
      // Pass compressed bodies through as-is, like the real ingress.
      decompress: false,
      duplex: 'half',
    } as RequestInit)
    return new Response(res.body, { status: res.status, statusText: res.statusText, headers: res.headers })
  },
})
console.log(`gateway :${port} -> start ${start} for ${START_PREFIXES.join(', ')}; next ${next} otherwise`)
