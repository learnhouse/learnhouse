import { relayToPostHog } from '@/lib/analytics/posthogRelay'

// PostHog relay (see lib/analytics/posthogRelay.ts). The client SDK points at
// api_host: '/lhrel'. proxy.ts does not run for these paths.
export const dynamic = 'force-dynamic'

function relay(req: Request) {
  return relayToPostHog(req)
}

export { relay as GET, relay as HEAD, relay as POST, relay as PUT, relay as PATCH, relay as DELETE, relay as OPTIONS }
