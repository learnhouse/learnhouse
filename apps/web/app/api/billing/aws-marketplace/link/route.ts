import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import {
  AWS_REGISTRATION_COOKIE,
  AwsMarketplaceApiError,
  linkRegistration,
} from "@services/billing/awsMarketplace";
import { listChargeableOrgSubscriptions } from "@services/billing/stripe";
import { badRequest, guardBilling, requireOrgBillingAccess } from "../../_lib";

// POST /api/billing/aws-marketplace/link
// Body: { orgId }
//
// Attach the AWS Marketplace subscription this browser arrived with to
// `orgId` and put the org on the plan AWS bills for. The caller must manage
// billing for that org. Refused while the org still has a Stripe plan
// subscription, so nobody pays twice. The registration cookie is dropped once
// the link succeeds, so one landing can't be replayed onto another org.
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  const blocked = await guardBilling();
  if (blocked) return blocked;

  let body: any;
  try {
    body = await request.json();
  } catch {
    return badRequest("Invalid JSON body");
  }
  const orgId = Number(body?.orgId);
  if (!Number.isInteger(orgId) || orgId <= 0) return badRequest("Missing required field: orgId");

  const access = await requireOrgBillingAccess(orgId);
  if ("error" in access) return access.error;

  const registrationId = (await cookies()).get(AWS_REGISTRATION_COOKIE)?.value;
  if (!registrationId) {
    return NextResponse.json(
      { error: "This AWS Marketplace link expired. Open LearnHouse again from your AWS subscription." },
      { status: 404 },
    );
  }

  try {
    const stripePlans = (await listChargeableOrgSubscriptions(String(orgId), access.user.email)).filter(
      (sub) => sub?.metadata?.type !== "pack",
    );
    if (stripePlans.length > 0) {
      return NextResponse.json(
        {
          error:
            "This organization already pays for a plan by card. Cancel it in Billing first, or contact hello@learnhouse.app and we will move it for you.",
        },
        { status: 409 },
      );
    }

    const linked = await linkRegistration(registrationId, orgId, access.user.userId);
    const response = NextResponse.json(linked);
    response.cookies.delete(AWS_REGISTRATION_COOKIE);
    return response;
  } catch (err) {
    if (err instanceof AwsMarketplaceApiError && err.status >= 400 && err.status < 500) {
      return NextResponse.json({ error: err.message }, { status: err.status });
    }
    console.error("[billing/aws-marketplace/link] failed:", err);
    return NextResponse.json({ error: "AWS Marketplace is unavailable right now. Try again in a minute." }, { status: 502 });
  }
}
