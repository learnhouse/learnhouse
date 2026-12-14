// Stripe billing next to AWS Marketplace: a plan switch is refused for an org
// AWS pays for, and the nightly reconcile also refreshes AWS subscriptions
// without letting an AWS failure break the Stripe pass.
//
// All fixtures are synthetic.

import { beforeEach, describe, expect, mock, test } from "bun:test";

mock.module("server-only", () => ({}));

let awsBilled = false;
let refreshImpl;
mock.module("@ee/services/billing/awsMarketplace", () => ({
  isAwsBilled: async () => awsBilled,
  refreshAll: async () => refreshImpl(),
}));

const stripeCalls = [];
mock.module("@services/billing/stripe", () => ({
  switchSubscriptionPlan: async (...args) => {
    stripeCalls.push(["switch", ...args]);
    return { updated: true };
  },
  reconcileAllOrgPlans: async () => {
    stripeCalls.push(["reconcile"]);
    return { checked: 3, changed: 0 };
  },
}));

mock.module("../app/api/billing/_lib.ts", () => ({
  guardBilling: async () => null,
  badRequest: (message) => Response.json({ error: message }, { status: 400 }),
  requireOrgBillingAccess: async () => ({ user: { email: "admin@example.test", userId: 1 } }),
  requireCronSecret: (request) =>
    request.headers.get("x-cron-secret") === "cron" ? null : Response.json({ error: "Forbidden" }, { status: 403 }),
}));

const sw = await import("../app/api/billing/switch/route.ts");
const reconcile = await import("../app/api/billing/cron/reconcile/route.ts");

function post(body) {
  return new Request("http://app.test/api/billing/switch", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

function cron() {
  return new Request("http://app.test/api/billing/cron/reconcile", { headers: { "x-cron-secret": "cron" } });
}

beforeEach(() => {
  awsBilled = false;
  stripeCalls.length = 0;
  refreshImpl = async () => ({ checked: 2, results: { unchanged: 2 }, errors: 0 });
});

describe("plan switch", () => {
  test("is refused for an org AWS Marketplace pays for", async () => {
    awsBilled = true;
    const res = await sw.POST(post({ orgId: 4242, newPlan: "business", newBilling: "monthly" }));
    expect(res.status).toBe(409);
    expect((await res.json()).error).toContain("AWS Marketplace");
    expect(stripeCalls).toHaveLength(0);
  });

  test("goes to Stripe otherwise", async () => {
    const res = await sw.POST(post({ orgId: 4242, newPlan: "business", newBilling: "monthly" }));
    expect(res.status).toBe(200);
    expect(stripeCalls).toHaveLength(1);
  });
});

describe("nightly reconcile", () => {
  test("reports the AWS refresh next to the Stripe pass", async () => {
    const res = await reconcile.GET(cron());
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({
      ok: true,
      checked: 3,
      changed: 0,
      awsMarketplace: { checked: 2, results: { unchanged: 2 }, errors: 0 },
    });
  });

  test("an AWS failure does not fail the Stripe pass", async () => {
    refreshImpl = async () => {
      throw new Error("api down");
    };
    const res = await reconcile.GET(cron());
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.ok).toBe(true);
    expect(body.checked).toBe(3);
    expect(body.awsMarketplace).toEqual({ error: "api down" });
  });
});
