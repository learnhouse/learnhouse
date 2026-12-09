// GET /api/billing/prices lists only what is on sale, the same catalog as the
// public pricing page. Retired plans and packs (Personal, Family, the AI credit
// pack, the old Free limits) are left out entirely; an org still on a retired
// plan gets its price from its own subscription.
//
// All fixtures are synthetic.

import { describe, expect, mock, test } from "bun:test";

mock.module("server-only", () => ({}));
mock.module("next/headers", () => ({
  headers: async () => new Headers(),
}));
mock.module("../app/api/billing/_lib", () => ({
  guardBilling: async () => null,
}));

const price = (monthly, annualTotal) => ({
  monthly,
  annualPerMonth: Math.round((annualTotal / 12) * 100) / 100,
  annualTotal,
  currency: "usd",
});
const limit = (members, admin_seats) => ({ courses: 0, members, admin_seats, ai_credits: 1000, storage: 0 });

mock.module("@services/billing/stripe", () => ({
  fetchPlanPrices: async () => ({
    standard: price(59, 564),
    pro: price(179, 1716),
    business: price(399, 3828),
    personal: price(11.25, 108),
    "personal-family": price(37.5, 360),
  }),
  fetchPackPrices: async () => ({ ai_500: { price: 5, currency: "usd" } }),
  fetchPlanLimits: async () => ({
    free: limit(10, 1),
    personal: limit(4, 1),
    "personal-family": limit(4, 4),
    standard: limit(0, 3),
    pro: limit(0, 10),
    business: limit(0, 25),
    enterprise: limit(0, 100),
  }),
}));

const route = await import("../app/api/billing/prices/route.ts");
const { onSalePriceCatalog, CURRENT_LIMIT_PLANS } = await import("../services/billing/priceCatalog.ts");
const { withSubscriptionPrice } = await import("../app/(hub)/_billing/plans.ts");

describe("GET /api/billing/prices", () => {
  test("lists only the plans on sale", async () => {
    const body = await (await route.GET()).json();
    expect(Object.keys(body.plans).sort()).toEqual(["business", "pro", "standard"]);
    expect(body.packs).toEqual({});
    expect(Object.keys(body.limits).sort()).toEqual(["business", "enterprise", "pro", "standard"]);
    expect(body.region).toBeDefined();
  });

  test("leaves retired plans, packs and old limits out entirely", async () => {
    const body = await (await route.GET()).json();
    const text = JSON.stringify(body);
    expect(body.legacy).toBeUndefined();
    for (const id of ["personal", "ai_500", "free"]) expect(text).not.toContain(`"${id}"`);
  });

  test("serves the prices it reads from Stripe unchanged", async () => {
    const body = await (await route.GET()).json();
    expect(body.plans.standard).toEqual(price(59, 564));
    expect(body.plans.pro.annualTotal).toBe(1716);
  });
});

describe("onSalePriceCatalog", () => {
  test("keeps Enterprise limits even though it is not self-serve", () => {
    expect(CURRENT_LIMIT_PLANS.has("enterprise")).toBe(true);
    const out = onSalePriceCatalog(
      { plans: {}, packs: {}, limits: { enterprise: 1, free: 2 } },
      { plans: new Set(), packs: new Set() },
    );
    expect(out.limits).toEqual({ enterprise: 1 });
  });

  test("tolerates missing maps", () => {
    const out = onSalePriceCatalog(
      { plans: undefined, packs: undefined, limits: undefined },
      { plans: new Set(["personal"]), packs: new Set() },
    );
    expect(out).toEqual({ plans: {}, packs: {}, limits: {} });
  });
});

describe("withSubscriptionPrice", () => {
  const onSale = { standard: price(59, 564) };

  test("adds a retired monthly plan's price from the subscription", () => {
    const out = withSubscriptionPrice(onSale, { plan: "personal", amount: 1125, currency: "eur", interval: "month" });
    expect(out.personal).toEqual({ monthly: 11.25, annualPerMonth: 0, annualTotal: 0, currency: "eur" });
    expect(out.standard).toEqual(onSale.standard);
  });

  test("adds a retired annual plan as a yearly total", () => {
    const out = withSubscriptionPrice(undefined, { plan: "personal-family", amount: 36000, interval: "year" });
    expect(out["personal-family"]).toEqual({ monthly: 0, annualPerMonth: 30, annualTotal: 360, currency: "usd" });
  });

  test("keeps the price list as is for plans on sale, no subscription or no amount", () => {
    expect(withSubscriptionPrice(onSale, { plan: "standard", amount: 4900, interval: "month" })).toBe(onSale);
    expect(withSubscriptionPrice(onSale, null)).toBe(onSale);
    expect(withSubscriptionPrice(onSale, { plan: "personal" })).toBe(onSale);
    expect(withSubscriptionPrice(onSale, { amount: 900 })).toBe(onSale);
  });
});
