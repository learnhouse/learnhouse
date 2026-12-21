// Same-origin relays to third parties: PostHog (/lhrel) and the Sentry tunnel
// (/monitoring, a rewrite added by withSentryConfig). Next forwards a
// rewrite's request headers to the destination as-is, session cookies
// (LH_access / LH_refresh) included, so the proxy strips credentials before
// the rewrites run (/monitoring and PostHog's /lhrel/static). PostHog
// ingestion is a route handler that strips them itself and skips the proxy
// (lib/analytics/posthogRelay.ts).

const RELAY_PATH = /^\/(lhrel|monitoring)(\/|$)/

/** Request headers that carry the user's credentials and must not leave us. */
const CREDENTIAL_HEADERS = ['cookie', 'authorization']

export function isThirdPartyRelayPath(pathname: string): boolean {
  return RELAY_PATH.test(pathname)
}

/** A copy of `headers` without cookies or authorization. */
export function withoutCredentialHeaders(headers: Headers): Headers {
  const stripped = new Headers(headers)
  for (const name of CREDENTIAL_HEADERS) stripped.delete(name)
  return stripped
}
