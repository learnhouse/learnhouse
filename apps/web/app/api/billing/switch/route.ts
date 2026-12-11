import { NextRequest, NextResponse } from "next/server";
import { switchSubscriptionPlan } from "@services/billing/stripe";
import { RETIRED_PLANS, type PlanId, type Billing } from "@services/billing/plans";
import { guardBilling, badRequest, requireOrgBillingAccess } from "../_lib";
import { isAwsBilled } from "@ee/services/billing/awsMarketplace";

// POST /api/billing/switch
// Body: { orgId, newPlan, newBilling, downgrade?, promotionCode? }
// → { scheduled, plan } (downgrade) | { updated, plan } (upgrade)
// Email comes from the authenticated session; caller must be an admin of orgId.
export async function POST(request: NextRequest) {
  const blocked = await guardBilling();
  if (blocked) return blocked;

  let body: any;
  try {
    body = await request.json();
  } catch {
    return badRequest("Invalid JSON body");
  }

  const { orgId, newPlan, newBilling, downgrade, promotionCode } = body ?? {};
  if (!orgId || !newPlan || !newBilling) {
    return badRequest("Missing required fields: orgId, newPlan, newBilling");
  }

  if (RETIRED_PLANS.has(String(newPlan))) {
    return NextResponse.json({ error: "This plan is no longer available" }, { status: 400 });
  }

  const access = await requireOrgBillingAccess(orgId);
  if ("error" in access) return access.error;

  if (await isAwsBilled(orgId)) {
    return NextResponse.json(
      { error: "This organization's plan is billed through AWS Marketplace. Change it from your AWS account." },
      { status: 409 },
    );
  }

  try {
    const result = await switchSubscriptionPlan(
      access.user.email,
      String(orgId),
      newPlan as PlanId,
      newBilling as Billing,
      Boolean(downgrade),
      promotionCode ? String(promotionCode) : undefined,
    );
    return NextResponse.json(result);
  } catch (err: any) {
    console.error("[billing/switch] failed:", err);
    return NextResponse.json(
      { error: err?.message ?? "Plan switch failed" },
      { status: err?.status === 409 || err?.status === 400 || err?.status === 403 ? err.status : 500 },
    );
  }
}
