import { NextRequest, NextResponse } from "next/server";
import { reconcileAllOrgPlans } from "@services/billing/stripe";
import { refreshAll as refreshAwsMarketplace } from "@ee/services/billing/awsMarketplace";
import { guardBilling, requireCronSecret } from "../../_lib";

// GET /api/billing/cron/reconcile  (requires header: x-cron-secret: $CRON_SECRET)
//
// Durable backstop that re-syncs every org's stored plan with Stripe (the
// source of truth). Catches missed `customer.subscription.deleted` webhooks
// (orgs stuck on a paid plan after cancel), billing-portal plan changes (stale
// metadata), and any dropped webhook delivery. Iterates ALL orgs, so it is
// gated by a shared cron secret; it must never be invocable from a browser.
export const dynamic = "force-dynamic";
export const maxDuration = 60;

export async function GET(request: NextRequest) {
  const blocked = await guardBilling();
  if (blocked) return blocked;

  const forbidden = requireCronSecret(request);
  if (forbidden) return forbidden;

  try {
    const result = await reconcileAllOrgPlans();
    console.log("[billing/cron/reconcile]", JSON.stringify(result));
    // AWS Marketplace subscriptions get the same backstop: re-read each
    // active one's entitlement, in case an EventBridge event was missed.
    // Best effort, so a Marketplace outage never fails the Stripe pass.
    let awsMarketplace: unknown = null;
    try {
      awsMarketplace = await refreshAwsMarketplace();
    } catch (err: any) {
      console.error("[billing/cron/reconcile] aws marketplace refresh failed:", err);
      awsMarketplace = { error: err?.message ?? "failed" };
    }
    return NextResponse.json({ ok: true, ...result, awsMarketplace });
  } catch (err: any) {
    console.error("[billing/cron/reconcile] failed:", err);
    return NextResponse.json({ ok: false, error: err?.message }, { status: 500 });
  }
}
