// AWS Marketplace routes on the web side: the fulfillment landing AWS posts
// buyers to, the registration read and org link behind the setup page, and the
// EventBridge webhook. The API calls are mocked; these pin the HTTP contract
// (redirects, cookie, status codes) and the checks that keep an org from paying
// twice.
//
// All fixtures are synthetic.

import { beforeEach, describe, expect, mock, test } from "bun:test";
import { NextRequest, NextResponse } from "next/server";

mock.module("server-only", () => ({}));

class AwsMarketplaceApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

let cookieValue = undefined;
mock.module("next/headers", () => ({
  cookies: async () => ({ get: (name) => (name === "LH_aws_marketplace" && cookieValue ? { value: cookieValue } : undefined) }),
  headers: async () => new Map(),
}));

const calls = [];
let resolveImpl;
let getRegistrationImpl;
let linkImpl;
let forwardImpl;
mock.module("@services/billing/awsMarketplace", () => ({
  AWS_REGISTRATION_COOKIE: "LH_aws_marketplace",
  AWS_REGISTRATION_MAX_AGE: 86400,
  AwsMarketplaceApiError,
  resolveRegistration: async (token) => {
    calls.push(["resolve", token]);
    return resolveImpl(token);
  },
  getRegistration: async (id) => {
    calls.push(["get", id]);
    return getRegistrationImpl(id);
  },
  linkRegistration: async (...args) => {
    calls.push(["link", ...args]);
    return linkImpl(...args);
  },
  forwardEvent: async (event) => {
    calls.push(["event", event]);
    return forwardImpl(event);
  },
  secretMatches: (provided, expected) => !!provided && !!expected && provided === expected,
}));

let chargeable = [];
mock.module("@services/billing/stripe", () => ({
  listChargeableOrgSubscriptions: async (orgId, email) => {
    calls.push(["stripe", orgId, email]);
    return chargeable;
  },
}));

let blocked = null;
let authed = { email: "buyer@example.test", userId: 77 };
let access = null;
mock.module("../app/api/billing/_lib.ts", () => ({
  guardBilling: async () => blocked,
  badRequest: (message) => Response.json({ error: message }, { status: 400 }),
  authenticateUser: async () => (authed ? authed : NextResponse.json({ error: "Unauthorized" }, { status: 401 })),
  requireOrgBillingAccess: async (orgId) => {
    calls.push(["access", orgId]);
    return access ?? { user: authed };
  },
}));

const landing = await import("../app/api/billing/aws-marketplace/route.ts");
const registrationRoute = await import("../app/api/billing/aws-marketplace/registration/route.ts");
const linkRoute = await import("../app/api/billing/aws-marketplace/link/route.ts");
const eventsRoute = await import("../app/api/billing/aws-marketplace/events/route.ts");


function formPost(fields, url = "https://app.example.test/api/billing/aws-marketplace") {
  const body = new URLSearchParams(fields);
  return new NextRequest(url, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: body.toString(),
  });
}

function jsonPost(url, body, headers = {}) {
  return new NextRequest(url, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

beforeEach(() => {
  calls.length = 0;
  cookieValue = undefined;
  blocked = null;
  authed = { email: "buyer@example.test", userId: 77 };
  access = null;
  chargeable = [];
  resolveImpl = async () => ({ registration_id: "reg_synthetic", status: "pending" });
  getRegistrationImpl = async () => ({ status: "pending", org_id: null, plan: "pro", account_hint: "4321" });
  linkImpl = async () => ({ status: "active", org_id: 4242, plan: "pro" });
  forwardImpl = async () => ({ matched: 1, results: { updated: 1 } });
  delete process.env.AWS_MARKETPLACE_EVENTS_SECRET;
});

describe("fulfillment landing (POST /api/billing/aws-marketplace)", () => {
  test("resolves the token, sets the registration cookie and redirects with 303", async () => {
    const res = await landing.POST(formPost({ "x-amzn-marketplace-token": "  tok-from-aws  " }));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("https://app.example.test/aws-marketplace");
    expect(calls).toEqual([["resolve", "tok-from-aws"]]);
    const cookie = res.cookies.get("LH_aws_marketplace");
    expect(cookie.value).toBe("reg_synthetic");
    expect(cookie.httpOnly).toBe(true);
    expect(cookie.secure).toBe(true);
    expect(cookie.sameSite).toBe("lax");
    expect(cookie.maxAge).toBe(86400);
  });

  test("a missing token goes to the setup page with an error and calls nothing", async () => {
    const res = await landing.POST(formPost({}));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("https://app.example.test/aws-marketplace?error=missing_token");
    expect(calls).toHaveLength(0);
  });

  test("a body that is not a form counts as a missing token", async () => {
    const res = await landing.POST(jsonPost("https://app.example.test/api/billing/aws-marketplace", "not a form"));
    expect(res.headers.get("location")).toContain("error=missing_token");
  });

  test("a token AWS rejects is reported as invalid", async () => {
    resolveImpl = async () => {
      throw new AwsMarketplaceApiError(400, "Invalid or expired AWS Marketplace token");
    };
    const res = await landing.POST(formPost({ "x-amzn-marketplace-token": "stale" }));
    expect(res.headers.get("location")).toContain("error=invalid_token");
    expect(res.cookies.get("LH_aws_marketplace")).toBeUndefined();
  });

  test("any other failure is reported as unavailable", async () => {
    resolveImpl = async () => {
      throw new AwsMarketplaceApiError(502, "AWS down");
    };
    const res = await landing.POST(formPost({ "x-amzn-marketplace-token": "tok" }));
    expect(res.headers.get("location")).toContain("error=unavailable");
  });

  test("is blocked outside SaaS billing", async () => {
    blocked = Response.json({ error: "Not found" }, { status: 404 });
    expect((await landing.POST(formPost({ "x-amzn-marketplace-token": "tok" }))).status).toBe(404);
    expect((await landing.GET(new NextRequest("https://app.example.test/api/billing/aws-marketplace"))).status).toBe(404);
    expect(calls).toHaveLength(0);
  });

  test("a plain GET lands on the setup page", async () => {
    const res = await landing.GET(new NextRequest("https://app.example.test/api/billing/aws-marketplace"));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("https://app.example.test/aws-marketplace");
  });
});

describe("registration read (GET /api/billing/aws-marketplace/registration)", () => {
  test("needs a signed-in user", async () => {
    authed = null;
    cookieValue = "reg_synthetic";
    expect((await registrationRoute.GET()).status).toBe(401);
    expect(calls).toHaveLength(0);
  });

  test("404 without the cookie", async () => {
    expect((await registrationRoute.GET()).status).toBe(404);
  });

  test("returns the registration for the cookie", async () => {
    cookieValue = "reg_synthetic";
    const res = await registrationRoute.GET();
    expect(res.status).toBe(200);
    expect((await res.json()).account_hint).toBe("4321");
    expect(calls).toEqual([["get", "reg_synthetic"]]);
  });

  test("passes an expired registration through as 404", async () => {
    cookieValue = "reg_old";
    getRegistrationImpl = async () => {
      throw new AwsMarketplaceApiError(404, "Registration not found or expired");
    };
    const res = await registrationRoute.GET();
    expect(res.status).toBe(404);
    expect((await res.json()).error).toBe("Registration not found or expired");
  });

  test("other failures are 502", async () => {
    cookieValue = "reg_synthetic";
    getRegistrationImpl = async () => {
      throw new Error("socket hang up");
    };
    expect((await registrationRoute.GET()).status).toBe(502);
  });

  test("is blocked outside SaaS billing", async () => {
    blocked = Response.json({ error: "Not found" }, { status: 404 });
    expect((await registrationRoute.GET()).status).toBe(404);
  });
});

describe("org link (POST /api/billing/aws-marketplace/link)", () => {
  const url = "https://app.example.test/api/billing/aws-marketplace/link";

  test("links the cookie's registration to the org for the caller", async () => {
    cookieValue = "reg_synthetic";
    const res = await linkRoute.POST(jsonPost(url, { orgId: 4242 }));
    expect(res.status).toBe(200);
    expect((await res.json()).status).toBe("active");
    // The registration cookie is spent: dropped so it can't be replayed.
    expect(res.cookies.get("LH_aws_marketplace")?.value).toBe("");
    expect(res.headers.get("set-cookie")).toContain("Expires=Thu, 01 Jan 1970");
    expect(calls).toEqual([
      ["access", 4242],
      ["stripe", "4242", "buyer@example.test"],
      ["link", "reg_synthetic", 4242, 77],
    ]);
  });

  test("rejects a bad body or org id", async () => {
    cookieValue = "reg_synthetic";
    expect((await linkRoute.POST(jsonPost(url, "{nope"))).status).toBe(400);
    expect((await linkRoute.POST(jsonPost(url, { orgId: "abc" }))).status).toBe(400);
    expect((await linkRoute.POST(jsonPost(url, { orgId: -3 }))).status).toBe(400);
    expect(calls).toHaveLength(0);
  });

  test("returns the access error for someone who cannot manage billing", async () => {
    cookieValue = "reg_synthetic";
    access = { error: Response.json({ error: "Forbidden" }, { status: 403 }) };
    expect((await linkRoute.POST(jsonPost(url, { orgId: 4242 }))).status).toBe(403);
    expect(calls.some((c) => c[0] === "link")).toBe(false);
  });

  test("404 when the browser has no registration", async () => {
    const res = await linkRoute.POST(jsonPost(url, { orgId: 4242 }));
    expect(res.status).toBe(404);
    expect(calls.some((c) => c[0] === "link")).toBe(false);
  });

  test("refuses an org that still pays for a plan by card", async () => {
    cookieValue = "reg_synthetic";
    chargeable = [{ id: "sub_card", status: "active", metadata: { org_id: "4242", type: "plan" } }];
    const res = await linkRoute.POST(jsonPost(url, { orgId: 4242 }));
    expect(res.status).toBe(409);
    expect((await res.json()).error).toContain("already pays for a plan by card");
    expect(calls.some((c) => c[0] === "link")).toBe(false);
  });

  test("an add-on pack alone does not block the link", async () => {
    cookieValue = "reg_synthetic";
    chargeable = [{ id: "sub_pack", status: "active", metadata: { org_id: "4242", type: "pack" } }];
    expect((await linkRoute.POST(jsonPost(url, { orgId: 4242 }))).status).toBe(200);
  });

  test("passes the API's 4xx through with its message", async () => {
    cookieValue = "reg_synthetic";
    linkImpl = async () => {
      throw new AwsMarketplaceApiError(409, "AWS has not confirmed this subscription yet");
    };
    const res = await linkRoute.POST(jsonPost(url, { orgId: 4242 }));
    expect(res.status).toBe(409);
    expect((await res.json()).error).toBe("AWS has not confirmed this subscription yet");
  });

  test("turns other failures into 502", async () => {
    cookieValue = "reg_synthetic";
    linkImpl = async () => {
      throw new AwsMarketplaceApiError(503, "upstream");
    };
    expect((await linkRoute.POST(jsonPost(url, { orgId: 4242 }))).status).toBe(502);
  });

  test("is blocked outside SaaS billing", async () => {
    blocked = Response.json({ error: "Not found" }, { status: 404 });
    expect((await linkRoute.POST(jsonPost(url, { orgId: 4242 }))).status).toBe(404);
  });
});

describe("EventBridge webhook (POST /api/billing/aws-marketplace/events)", () => {
  const url = "https://app.example.test/api/billing/aws-marketplace/events";
  const event = {
    "detail-type": "License Updated - Manufacturer",
    source: "aws.agreement-marketplace",
    detail: { license: { licenseArn: "arn:aws:license-manager::111122223333:license:l-synthetic" } },
  };

  test("refuses calls without the shared secret", async () => {
    process.env.AWS_MARKETPLACE_EVENTS_SECRET = "s3cret";
    expect((await eventsRoute.POST(jsonPost(url, event))).status).toBe(403);
    expect((await eventsRoute.POST(jsonPost(url, event, { "x-aws-marketplace-secret": "wrong" }))).status).toBe(403);
    expect(calls).toHaveLength(0);
  });

  test("refuses everything when no secret is configured", async () => {
    expect((await eventsRoute.POST(jsonPost(url, event, { "x-aws-marketplace-secret": "" }))).status).toBe(403);
  });

  test("forwards the detail type and detail", async () => {
    process.env.AWS_MARKETPLACE_EVENTS_SECRET = "s3cret";
    const res = await eventsRoute.POST(jsonPost(url, event, { "x-aws-marketplace-secret": "s3cret" }));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true, matched: 1, results: { updated: 1 } });
    expect(calls).toEqual([["event", { "detail-type": event["detail-type"], detail: event.detail }]]);
  });

  test("400 on a body that is not JSON", async () => {
    process.env.AWS_MARKETPLACE_EVENTS_SECRET = "s3cret";
    expect((await eventsRoute.POST(jsonPost(url, "{", { "x-aws-marketplace-secret": "s3cret" }))).status).toBe(400);
  });

  test("an event with no detail forwards nulls", async () => {
    process.env.AWS_MARKETPLACE_EVENTS_SECRET = "s3cret";
    await eventsRoute.POST(jsonPost(url, {}, { "x-aws-marketplace-secret": "s3cret" }));
    expect(calls).toEqual([["event", { "detail-type": null, detail: null }]]);
  });

  test("a failed forward answers 502 so EventBridge retries", async () => {
    process.env.AWS_MARKETPLACE_EVENTS_SECRET = "s3cret";
    forwardImpl = async () => {
      throw new Error("api down");
    };
    expect((await eventsRoute.POST(jsonPost(url, event, { "x-aws-marketplace-secret": "s3cret" }))).status).toBe(502);
  });

  test("is blocked outside SaaS billing", async () => {
    blocked = Response.json({ error: "Not found" }, { status: 404 });
    expect((await eventsRoute.POST(jsonPost(url, event))).status).toBe(404);
  });
});
