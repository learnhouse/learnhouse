import { NextRequest, NextResponse } from "next/server";
import {
  AWS_REGISTRATION_COOKIE,
  AWS_REGISTRATION_MAX_AGE,
  AwsMarketplaceApiError,
  resolveRegistration,
} from "@services/billing/awsMarketplace";
import { guardBilling } from "../_lib";

// POST /api/billing/aws-marketplace
//
// The fulfillment URL of the LearnHouse listing on AWS Marketplace. After a
// buyer subscribes, AWS sends their browser here with a form POST carrying
// `x-amzn-marketplace-token`. We resolve it through the API, keep only our own
// registration id (httpOnly cookie, never the AWS token) and send the buyer to
// the setup page, where they sign in and pick the organization.
export const dynamic = "force-dynamic";

const SETUP_PATH = "/aws-marketplace";

function setupRedirect(request: NextRequest, error?: string): NextResponse {
  const url = new URL(SETUP_PATH, request.url);
  if (error) url.searchParams.set("error", error);
  // 303 turns AWS's POST into a GET of the setup page.
  return NextResponse.redirect(url, 303);
}

export async function POST(request: NextRequest) {
  const blocked = await guardBilling();
  if (blocked) return blocked;

  let token = "";
  try {
    const form = await request.formData();
    token = String(form.get("x-amzn-marketplace-token") ?? "").trim();
  } catch {
    token = "";
  }
  if (!token) return setupRedirect(request, "missing_token");

  try {
    const registration = await resolveRegistration(token);
    const response = setupRedirect(request);
    response.cookies.set(AWS_REGISTRATION_COOKIE, registration.registration_id, {
      httpOnly: true,
      secure: request.nextUrl.protocol === "https:",
      // Lax: the cookie must ride along on the redirect that follows AWS's
      // cross-site POST, and on the buyer's sign-in round trip.
      sameSite: "lax",
      path: "/",
      maxAge: AWS_REGISTRATION_MAX_AGE,
    });
    return response;
  } catch (err) {
    console.error("[billing/aws-marketplace] resolve failed:", err);
    const invalid = err instanceof AwsMarketplaceApiError && err.status === 400;
    return setupRedirect(request, invalid ? "invalid_token" : "unavailable");
  }
}

// Someone opening the fulfillment URL directly lands on the setup page, which
// explains how to get here from AWS.
export async function GET(request: NextRequest) {
  const blocked = await guardBilling();
  if (blocked) return blocked;
  return setupRedirect(request);
}
