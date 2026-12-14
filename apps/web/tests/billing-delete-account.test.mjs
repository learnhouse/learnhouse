// Deleting an account also deletes the organizations it is the only admin of.
// Their subscriptions must stop with them, and nobody else's may be touched.
//
// All fixtures are synthetic.

import { afterEach, beforeEach, describe, expect, mock, test } from "bun:test";

mock.module("server-only", () => ({}));

process.env.NEXT_PUBLIC_LEARNHOUSE_API_URL = "http://api.test/api/v1/";

const ADMIN = { id: 1 };
const INSTRUCTOR = { id: 3 };

let billingOn;
let caller;
mock.module("../app/api/billing/_lib.ts", () => ({
  guardBilling: async () => (billingOn ? null : Response.json({ error: "Not found" }, { status: 404 })),
  authenticateUser: async () => caller,
}));

let subscriptions;
let lookups;
let canceled;
let cancelFails;
mock.module("@services/billing/stripe", () => ({
  listChargeableOrgSubscriptions: async (orgId, email) => {
    lookups.push([orgId, email]);
    const found = subscriptions[orgId] ?? [];
    if (found instanceof Error) throw found;
    return found;
  },
  cancelSubscriptionsNow: async (subs) => {
    const ids = subs.map((s) => s.id);
    if (cancelFails) return { canceled: [], failed: ids.map((id) => ({ id, error: "stripe is down" })) };
    canceled.push(...ids);
    return { canceled: ids, failed: [] };
  },
}));

const { POST } = await import("../app/api/billing/delete-account/route.ts");
const { deleteAccount } = await import("../services/settings/deleteAccount.ts");

const realFetch = globalThis.fetch;
const realError = console.error;
let calls;
let respond;
let errors;

beforeEach(() => {
  billingOn = true;
  caller = {
    email: "owner@example.test",
    userId: 42,
    token: "tok",
    roles: [
      { role: ADMIN, org: { id: 10 } },
      { role: ADMIN, org: { id: 11 } },
      { role: INSTRUCTOR, org: { id: 12 } },
      { role: ADMIN, org: { id: 13, is_demo: true } },
    ],
  };
  subscriptions = { 10: [{ id: "sub_plan" }, { id: "sub_pack" }], 11: [{ id: "sub_shared_org" }] };
  lookups = [];
  canceled = [];
  cancelFails = false;
  calls = [];
  errors = [];
  console.error = (...args) => errors.push(args);
  respond = () => Response.json({ detail: "User deleted successfully", deleted_org_ids: [10] });
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init?.method, headers: init?.headers });
    return respond(String(url), init);
  };
});

afterEach(() => {
  globalThis.fetch = realFetch;
  console.error = realError;
});

const post = () => POST(new Request("http://app.test/api/billing/delete-account", { method: "POST" }));

describe("POST /api/billing/delete-account", () => {
  test("cancels the plan and packs of the deleted org only", async () => {
    const res = await post();
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ deleted: true, canceledSubscriptions: 2 });
    expect(canceled).toEqual(["sub_plan", "sub_pack"]);
  });

  test("deletes the caller's own account with the caller's token", async () => {
    await post();
    expect(calls).toHaveLength(1);
    expect(calls[0].method).toBe("DELETE");
    expect(calls[0].url).toEndWith("users/user_id/42");
    expect(calls[0].headers.Authorization).toBe("Bearer tok");
  });

  test("only looks up orgs the caller is an admin of, never the demo", async () => {
    await post();
    expect(lookups).toEqual([["10", "owner@example.test"], ["11", "owner@example.test"]]);
  });

  test("deletes nothing when the subscriptions can't be read", async () => {
    subscriptions[11] = new Error("stripe is down");
    const res = await post();
    expect(res.status).toBe(502);
    expect(calls).toHaveLength(0);
    expect(canceled).toEqual([]);
  });

  test("cancels nothing when the API refuses the delete", async () => {
    respond = () => Response.json({ detail: "nope" }, { status: 403 });
    const res = await post();
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: "nope" });
    expect(canceled).toEqual([]);
  });

  test("cancels nothing when the API can't be reached, and says which subscriptions to check", async () => {
    respond = () => {
      throw new Error("socket hang up");
    };
    const res = await post();
    expect(res.status).toBe(502);
    expect(canceled).toEqual([]);
    expect(JSON.stringify(errors)).toContain("sub_plan");
  });

  test("covers an org the session didn't list yet", async () => {
    subscriptions[99] = [{ id: "sub_new_org" }];
    respond = () => Response.json({ detail: "ok", deleted_org_ids: [99] });
    expect((await (await post()).json()).canceledSubscriptions).toBe(1);
    expect(canceled).toEqual(["sub_new_org"]);
  });

  test("still succeeds when that late lookup fails, and logs it", async () => {
    subscriptions[99] = new Error("stripe is down");
    respond = () => Response.json({ detail: "ok", deleted_org_ids: [99, 10] });
    const res = await post();
    expect(res.status).toBe(200);
    expect(canceled).toEqual(["sub_plan", "sub_pack"]);
    expect(JSON.stringify(errors)).toContain("99");
  });

  test("guesses nothing when the API doesn't say which orgs went", async () => {
    respond = () => Response.json({ detail: "User deleted successfully" });
    const res = await post();
    expect(res.status).toBe(200);
    expect(canceled).toEqual([]);
    expect(JSON.stringify(errors)).toContain("sub_plan");
  });

  test("the account stays deleted when a cancel fails, and it is logged", async () => {
    cancelFails = true;
    const res = await post();
    expect(res.status).toBe(200);
    expect((await res.json()).canceledSubscriptions).toBe(0);
    expect(JSON.stringify(errors)).toContain("sub_plan");
  });

  test("needs a signed-in caller who isn't impersonating", async () => {
    const { NextResponse } = await import("next/server");
    caller = NextResponse.json({ error: "Unauthorized" }, { status: 401 });
    expect((await post()).status).toBe(401);
    expect(calls).toHaveLength(0);
  });

  test("is a 404 without SaaS billing", async () => {
    billingOn = false;
    expect((await post()).status).toBe(404);
    expect(calls).toHaveLength(0);
  });
});

describe("deleteAccount", () => {
  test("goes through billing", async () => {
    respond = () => Response.json({ deleted: true, canceledSubscriptions: 0 });
    await deleteAccount(42, "tok");
    expect(calls.map((c) => c.url)).toEqual(["/api/billing/delete-account"]);
    expect(calls[0].headers.Authorization).toBe("Bearer tok");
  });

  test("calls the API directly on deployments without billing", async () => {
    respond = (url) =>
      url.startsWith("/api/billing") ? Response.json({ error: "Not found" }, { status: 404 }) : Response.json({ detail: "ok" });
    await deleteAccount(42, "tok");
    expect(calls).toHaveLength(2);
    expect(calls[1].method).toBe("DELETE");
    expect(calls[1].url).toEndWith("users/user_id/42");
  });

  test("does not fall back when billing refuses", async () => {
    respond = () => Response.json({ error: "Could not check" }, { status: 502 });
    await expect(deleteAccount(42, "tok")).rejects.toThrow();
    expect(calls).toHaveLength(1);
  });
});
