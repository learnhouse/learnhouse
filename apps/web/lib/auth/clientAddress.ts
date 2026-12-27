// Server-only. Tells the API which address a request came from when this
// server calls it on a visitor's behalf.
//
// X-Forwarded-For alone is not enough: when the call goes back out through a
// public proxy, that proxy replaces it with this server's own address. So the
// values received here are also sent in a header of our own, signed with the
// key both servers share. Without the key nothing extra is sent.
//
// The API side is get_client_ip in apps/api/src/services/security/rate_limiting.py.
import { createHmac } from 'crypto'

export const CLIENT_ADDRESS_HEADER = 'x-learnhouse-client-address'

const KEY_CONTEXT = 'learnhouse/client-address/v1'

export function signedClientAddress(incoming: Headers, now = Date.now()): Record<string, string> {
  // Same two names as services/billing/orgPlan.ts.
  const secret = process.env.CLOUD_INTERNAL_KEY || process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY
  const forwardedFor = incoming.get('x-forwarded-for') || ''
  const realIp = incoming.get('x-real-ip') || ''
  if (!secret || (!forwardedFor && !realIp)) return {}

  // Relayed as received: the API owns the rules for reading the list.
  const body = Buffer.from(JSON.stringify({ forwardedFor, realIp, iat: now })).toString('base64url')
  // Derived key, so the shared secret itself never signs anything.
  const key = createHmac('sha256', secret).update(KEY_CONTEXT).digest()
  const signature = createHmac('sha256', key).update(body).digest('base64url')
  return { [CLIENT_ADDRESS_HEADER]: `${body}.${signature}` }
}
