import { NextRequest, NextResponse } from "next/server";
import { forwardEvent, secretMatches } from "@services/billing/awsMarketplace";
import { guardBilling } from "../../_lib";

// POST /api/billing/aws-marketplace/events
// Header: x-aws-marketplace-secret: $AWS_MARKETPLACE_EVENTS_SECRET
//
// Target of the EventBridge API destination in the seller account, for the
// `aws.agreement-marketplace` events (Purchase Agreement Created / License
// Updated - Manufacturer). The API re-reads the entitlement from AWS for the
// license named in the event, so the event itself is only a hint; the shared
// secret keeps strangers from making us call AWS.
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  const blocked = await guardBilling();
  if (blocked) return blocked;

  if (!secretMatches(request.headers.get("x-aws-marketplace-secret"), process.env.AWS_MARKETPLACE_EVENTS_SECRET)) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  let event: any;
  try {
    event = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  try {
    const result = await forwardEvent({ "detail-type": event?.["detail-type"] ?? null, detail: event?.detail ?? null });
    console.log("[billing/aws-marketplace/events]", event?.["detail-type"], JSON.stringify(result));
    return NextResponse.json({ ok: true, ...result });
  } catch (err) {
    // A 5xx makes EventBridge retry the delivery.
    console.error("[billing/aws-marketplace/events] failed:", err);
    return NextResponse.json({ ok: false }, { status: 502 });
  }
}
