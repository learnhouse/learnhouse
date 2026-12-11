import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import {
  AWS_REGISTRATION_COOKIE,
  AwsMarketplaceApiError,
  getRegistration,
} from "@services/billing/awsMarketplace";
import { authenticateUser, guardBilling } from "../../_lib";

// GET /api/billing/aws-marketplace/registration
//
// The AWS Marketplace subscription this browser arrived with (from the
// httpOnly cookie the fulfillment route set), for the setup page. Signed-in
// users only: it says which AWS account bought what.
export const dynamic = "force-dynamic";

export async function GET() {
  const blocked = await guardBilling();
  if (blocked) return blocked;

  const user = await authenticateUser();
  if (user instanceof NextResponse) return user;

  const registrationId = (await cookies()).get(AWS_REGISTRATION_COOKIE)?.value;
  if (!registrationId) {
    return NextResponse.json({ error: "No AWS Marketplace subscription in progress" }, { status: 404 });
  }

  try {
    return NextResponse.json(await getRegistration(registrationId));
  } catch (err) {
    if (err instanceof AwsMarketplaceApiError && err.status === 404) {
      return NextResponse.json({ error: err.message }, { status: 404 });
    }
    console.error("[billing/aws-marketplace/registration] failed:", err);
    return NextResponse.json({ error: "AWS Marketplace is unavailable right now" }, { status: 502 });
  }
}
