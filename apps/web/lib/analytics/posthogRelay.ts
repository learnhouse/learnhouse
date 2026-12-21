// Same-origin relay to PostHog (EU cloud) behind /lhrel, so adblockers don't
// strip ingestion. Not PostHog's suggested '/ingest': uBlock Origin and AdGuard
// lists block '/ingest/*ip=' (the SDK adds ip= to its requests), so that path
// lost every visitor running them. '/lhrel' matches no filter list.
//
// Ingestion (/lhrel/e/, /lhrel/s/, /lhrel/flags/, ...) goes through the route
// handler in app/lhrel/[[...path]]/route.ts, which calls relayToPostHog below.
// It used to be a next.config rewrite with proxy.ts matching /lhrel only to
// strip the session cookies first, but Next holds any POST that runs the proxy
// until its whole body has arrived (it buffers the body so the proxy could
// read it): every session-recording upload sat in memory before being sent on.
// The handler strips the same headers and pipes the body as it arrives.
//
// The SDK's static scripts (/lhrel/static/*) stay a next.config rewrite behind
// the proxy: they are GETs, so nothing is buffered, and a rewrite passes the
// compressed bytes through where a route handler response would be
// re-compressed on every request.

import http from 'node:http'
import https from 'node:https'
import { Readable } from 'node:stream'
import type { ReadableStream as NodeReadableStream } from 'node:stream/web'
import zlib from 'node:zlib'

export const POSTHOG_RELAY_PREFIX = '/lhrel'

export const POSTHOG_INGEST_ORIGIN = 'https://eu.i.posthog.com'

// The rewrite gave up after 30 s (Next's default proxyTimeout).
const UPSTREAM_TIMEOUT_MS = 30_000

// Credentials (the user's LearnHouse session) never leave us. The rest are
// hop-by-hop headers about our connection, and accept-encoding: Next drops
// content-encoding from route handler responses and compresses them itself,
// so PostHog must answer uncompressed.
const DROP_REQUEST_HEADERS = new Set([
  'cookie',
  'authorization',
  'host',
  'connection',
  'keep-alive',
  'proxy-connection',
  'transfer-encoding',
  'upgrade',
  'te',
  'trailer',
  'accept-encoding',
])

const DROP_RESPONSE_HEADERS = new Set([
  'connection',
  'keep-alive',
  'transfer-encoding',
  'trailer',
  'upgrade',
  'content-encoding',
  'content-length',
])

/**
 * Where a /lhrel request goes. Path and query are kept exactly as the SDK sent
 * them (trailing slash included). Null for paths outside the relay.
 */
export function posthogRelayTarget(url: URL, origin: string = POSTHOG_INGEST_ORIGIN): URL | null {
  const { pathname, search } = url
  if (pathname !== POSTHOG_RELAY_PREFIX && !pathname.startsWith(`${POSTHOG_RELAY_PREFIX}/`)) return null
  const rest = pathname.slice(POSTHOG_RELAY_PREFIX.length) || '/'
  // Set the path on a URL already pinned to the PostHog origin: resolving
  // `${rest}` against it would treat '//other.host/x' as protocol-relative
  // and send the request (with the caller's body) to another host.
  const target = new URL(origin)
  target.pathname = rest
  target.search = search
  return target
}

/** Request headers to send upstream: no credentials, no hop-by-hop headers. */
export function posthogRelayRequestHeaders(
  incoming: Headers,
  target: URL,
  requestHost = incoming.get('host') || '',
): Record<string, string> {
  const out: Record<string, string> = {}
  incoming.forEach((value, key) => {
    if (!DROP_REQUEST_HEADERS.has(key)) out[key] = value
  })
  // What the rewrite sent: the target's Host (changeOrigin) and ours in
  // x-forwarded-host.
  out.host = target.host
  if (!out['x-forwarded-host']) out['x-forwarded-host'] = requestHost
  return out
}

function responseHeaders(res: http.IncomingMessage): Headers {
  const headers = new Headers()
  const raw = res.rawHeaders
  for (let i = 0; i < raw.length; i += 2) {
    if (DROP_RESPONSE_HEADERS.has(raw[i].toLowerCase())) continue
    headers.append(raw[i], raw[i + 1])
  }
  return headers
}

/** The response body, decoded if PostHog compressed it anyway. */
function decodedBody(res: http.IncomingMessage): Readable {
  const encoding = String(res.headers['content-encoding'] || '').trim().toLowerCase()
  const decoder =
    encoding === 'gzip' || encoding === 'x-gzip'
      ? zlib.createGunzip()
      : encoding === 'br'
        ? zlib.createBrotliDecompress()
        : encoding === 'deflate'
          ? zlib.createInflate()
          : encoding === 'zstd' && typeof zlib.createZstdDecompress === 'function'
            ? zlib.createZstdDecompress()
            : null
  if (!decoder) return res
  res.on('error', (err) => decoder.destroy(err))
  return res.pipe(decoder)
}

/** Forward one /lhrel request to PostHog, streaming both bodies. */
export async function relayToPostHog(req: Request, origin: string = POSTHOG_INGEST_ORIGIN): Promise<Response> {
  const url = new URL(req.url)
  const target = posthogRelayTarget(url, origin)
  if (!target) return new Response('Not Found', { status: 404 })

  const method = req.method
  const hasBody = method !== 'GET' && method !== 'HEAD' && req.body !== null
  const send = target.protocol === 'https:' ? https.request : http.request

  return new Promise<Response>((resolve) => {
    let settled = false
    const fail = (status: number) => {
      if (settled) return
      settled = true
      resolve(new Response(status === 504 ? 'Gateway Timeout' : 'Bad Gateway', { status }))
    }

    const upstream = send(target, {
      method,
      headers: posthogRelayRequestHeaders(req.headers, target, req.headers.get('host') || url.host),
      timeout: UPSTREAM_TIMEOUT_MS,
      signal: req.signal,
    })
    upstream.on('timeout', () => {
      upstream.destroy()
      fail(504)
    })
    upstream.on('error', () => fail(502))
    upstream.on('response', (res) => {
      if (settled) {
        res.destroy()
        return
      }
      settled = true
      const noBody = method === 'HEAD' || res.statusCode === 204 || res.statusCode === 304
      if (noBody) res.resume()
      resolve(
        new Response(noBody ? null : (Readable.toWeb(decodedBody(res)) as ReadableStream<Uint8Array>), {
          status: res.statusCode ?? 502,
          statusText: res.statusMessage,
          headers: responseHeaders(res),
        }),
      )
    })

    if (hasBody) {
      const body = Readable.fromWeb(req.body as unknown as NodeReadableStream<Uint8Array>)
      body.on('error', (err) => upstream.destroy(err))
      body.pipe(upstream)
    } else {
      upstream.end()
    }
  })
}
