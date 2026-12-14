import { NextRequest, NextResponse } from "next/server";
import { getServerAPIUrl } from "@services/config/config";
import { cancelSubscriptionsNow, listChargeableOrgSubscriptions } from "@services/billing/stripe";
import { guardBilling, authenticateUser } from "../_lib";

// Built-in admin role id, the one the backend checks to find a sole admin.
const ADMIN_ROLE_ID = 1;

// POST /api/billing/delete-account
// Deletes the caller's own account, then cancels every subscription billing for
// an organization that went with it. The backend deletes the organizations the
// user is the only admin of, but leaves Stripe untouched, so they kept being
// charged for.
//
// Same order as delete-org: subscriptions are looked up first, and if that
// fails nothing is deleted. Only the backend knows which organizations it
// removed, so nothing is canceled for one it didn't name: an organization with
// another admin lives on and keeps its plan.
//
// On deployments without SaaS billing this route 404s and the client deletes
// through the backend directly.
export async function POST(request: NextRequest) {
  const blocked = await guardBilling();
  if (blocked) return blocked;

  const bearer = request.headers.get("authorization")?.replace(/^Bearer\s+/i, "") || undefined;
  const user = await authenticateUser(bearer);
  if (user instanceof NextResponse) return user;

  const adminOrgIds = new Set<string>(
    user.roles
      .filter((r: any) => r?.role?.id === ADMIN_ROLE_ID && r?.org?.id != null && r.org.is_demo !== true)
      .map((r: any) => String(r.org.id)),
  );

  const byOrg = new Map<string, any[]>();
  try {
    for (const orgId of adminOrgIds) {
      byOrg.set(orgId, await listChargeableOrgSubscriptions(orgId, user.email));
    }
  } catch (err) {
    console.error(`[billing/delete-account] subscription lookup failed for user ${user.userId}:`, err);
    return NextResponse.json(
      { error: "Could not check your subscriptions, so nothing was deleted. Please try again." },
      { status: 502 },
    );
  }
  const candidateIds = () => Array.from(byOrg.values()).flat().map((sub) => sub.id);

  let res: Response;
  try {
    res = await fetch(`${getServerAPIUrl()}users/user_id/${user.userId}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${user.token}` },
      cache: "no-store",
    });
  } catch (err) {
    // The delete may still have gone through, so leave a trace of what to check.
    console.error(
      `[billing/delete-account] no answer deleting user ${user.userId}; check subscriptions:`,
      candidateIds(),
      err,
    );
    return NextResponse.json({ error: "Could not delete your account. Please try again." }, { status: 502 });
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    return NextResponse.json(data ?? { error: res.statusText }, { status: res.status });
  }

  if (!Array.isArray(data?.deleted_org_ids)) {
    // An API from before this field, mid-rollout. Canceling on a guess could
    // take the plan away from a living organization.
    if (candidateIds().length > 0) {
      console.error(
        `[billing/delete-account] user ${user.userId} deleted but the API didn't name the deleted organizations; check subscriptions:`,
        candidateIds(),
      );
    }
    return NextResponse.json({ deleted: true, canceledSubscriptions: 0 });
  }

  const toCancel: any[] = [];
  for (const orgId of data.deleted_org_ids.map(String)) {
    const known = byOrg.get(orgId);
    if (known) {
      toCancel.push(...known);
      continue;
    }
    // Not in the session's roles, e.g. made admin moments ago.
    try {
      toCancel.push(...(await listChargeableOrgSubscriptions(orgId, user.email)));
    } catch (err) {
      console.error(`[billing/delete-account] org ${orgId} deleted but its subscriptions couldn't be read:`, err);
    }
  }

  const { canceled, failed } = await cancelSubscriptionsNow(toCancel);
  if (failed.length > 0) {
    // The orgs are gone and these will keep charging; someone has to cancel them by hand.
    console.error(`[billing/delete-account] user ${user.userId} deleted but subscriptions are still live:`, failed);
  }

  return NextResponse.json({ deleted: true, canceledSubscriptions: canceled.length });
}
