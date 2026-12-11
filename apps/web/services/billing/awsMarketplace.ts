import "server-only";
// AWS Marketplace fulfillment, web side.
//
// AWS posts a buyer to /api/billing/aws-marketplace with a registration token.
// The API resolves it (ResolveCustomer) and hands back our own random
// registration id, which rides in an httpOnly cookie to the setup page at
// /aws-marketplace. There the buyer signs in and picks the organization; the
// API reads the entitlement and writes the plan. AWS agreement events reach
// /api/billing/aws-marketplace/events through an EventBridge API destination.
//
// All AWS calls and records live in the API (cloud_internal/aws_marketplace);
// this module only forwards to it with the internal key, like orgPlan.ts.
import { getServerAPIUrl } from "@services/config/config";

export const AWS_REGISTRATION_COOKIE = "LH_aws_marketplace";
// Matches the API's registration lifetime.
export const AWS_REGISTRATION_MAX_AGE = 24 * 60 * 60;

export interface AwsRegistration {
  status: "pending" | "active" | "ended";
  org_id: number | null;
  plan: string | null;
  dimension: string | null;
  expires_at: string | null;
  account_hint: string;
}

export interface AwsOrgBilling {
  managed: boolean;
  plan?: string | null;
  expires_at?: string | null;
}

/** An error the API answered with, carrying its status and message. */
export class AwsMarketplaceApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "AwsMarketplaceApiError";
  }
}

function internalKey(): string {
  const key = process.env.CLOUD_INTERNAL_KEY || process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY || "";
  if (!key) {
    throw new Error(
      "[awsMarketplace] internal key unset; set CLOUD_INTERNAL_KEY on the web deployment",
    );
  }
  return key;
}

async function call<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const res = await fetch(`${getServerAPIUrl()}cloud_internal/aws_marketplace/${path}`, {
    method: init.method ?? "GET",
    // The landing and the webhook both wait on this; AWS calls inside the API
    // are quick, so bound it well under any upstream timeout.
    signal: AbortSignal.timeout(20_000),
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      "X-Internal-Key": internalKey(),
    },
    ...(init.body !== undefined ? { body: JSON.stringify(init.body) } : {}),
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      // keep the status line
    }
    throw new AwsMarketplaceApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export function resolveRegistration(registrationToken: string) {
  return call<AwsRegistration & { registration_id: string }>("resolve", {
    method: "POST",
    body: { registration_token: registrationToken },
  });
}

export function getRegistration(registrationId: string) {
  return call<AwsRegistration>(`registrations/${encodeURIComponent(registrationId)}`);
}

export function linkRegistration(registrationId: string, orgId: number, userId?: number) {
  return call<AwsRegistration>("link", {
    method: "POST",
    body: { registration_id: registrationId, org_id: orgId, user_id: userId ?? null },
  });
}

export function forwardEvent(event: unknown) {
  return call<{ matched: number; results: Record<string, number> }>("events", {
    method: "POST",
    body: event,
  });
}

export function refreshAll() {
  return call<{ checked: number; results: Record<string, number>; errors: number }>("refresh", {
    method: "POST",
  });
}

export function getOrgAwsBilling(orgId: string | number) {
  return call<AwsOrgBilling>(`orgs/${encodeURIComponent(String(orgId))}`);
}

/**
 * Whether AWS Marketplace pays for `orgId`. Fails open (false) when the API
 * can't say: Stripe checkout must keep working if this lookup is down, and the
 * API's plan write still refuses to touch an AWS-billed org.
 */
export async function isAwsBilled(orgId: string | number): Promise<boolean> {
  try {
    return (await getOrgAwsBilling(orgId)).managed === true;
  } catch (err) {
    console.error("[awsMarketplace] org billing lookup failed:", err);
    return false;
  }
}

/** Constant-time compare for the EventBridge shared secret. */
export function secretMatches(provided: string | null, expected: string | undefined): boolean {
  if (!provided || !expected) return false;
  const a = new TextEncoder().encode(provided);
  const b = new TextEncoder().encode(expected);
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}
