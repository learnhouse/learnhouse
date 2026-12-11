// The web module that forwards AWS Marketplace work to the API: paths,
// methods, the internal key, error mapping, the fail-open billing check and
// the webhook secret compare.
//
// All fixtures are synthetic.

import { afterEach, beforeEach, describe, expect, mock, test } from "bun:test";

mock.module("server-only", () => ({}));
mock.module("@services/config/config", () => ({
  getServerAPIUrl: () => "http://api.test/api/v1/",
}));

const svc = await import("../services/billing/awsMarketplace.ts");

let calls;
let reply;
let originalFetch;
let originalKeys;

beforeEach(() => {
  calls = [];
  reply = () => new Response(JSON.stringify({ ok: true }), { status: 200 });
  originalFetch = globalThis.fetch;
  originalKeys = [process.env.CLOUD_INTERNAL_KEY, process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY];
  process.env.CLOUD_INTERNAL_KEY = "internal-key";
  delete process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return reply(url, init);
  };
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  const [a, b] = originalKeys;
  if (a === undefined) delete process.env.CLOUD_INTERNAL_KEY;
  else process.env.CLOUD_INTERNAL_KEY = a;
  if (b === undefined) delete process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY;
  else process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY = b;
});

const BASE = "http://api.test/api/v1/cloud_internal/aws_marketplace/";

describe("API calls", () => {
  test("each helper hits its path with the internal key", async () => {
    await svc.resolveRegistration("tok");
    await svc.getRegistration("reg/1");
    await svc.linkRegistration("reg1", 4242, 77);
    await svc.linkRegistration("reg1", 4242);
    await svc.forwardEvent({ "detail-type": "x", detail: {} });
    await svc.refreshAll();
    await svc.getOrgAwsBilling(4242);

    expect(calls.map((c) => [c.init.method, c.url])).toEqual([
      ["POST", `${BASE}resolve`],
      ["GET", `${BASE}registrations/reg%2F1`],
      ["POST", `${BASE}link`],
      ["POST", `${BASE}link`],
      ["POST", `${BASE}events`],
      ["POST", `${BASE}refresh`],
      ["GET", `${BASE}orgs/4242`],
    ]);
    for (const c of calls) expect(c.init.headers["X-Internal-Key"]).toBe("internal-key");
    expect(JSON.parse(calls[0].init.body)).toEqual({ registration_token: "tok" });
    expect(calls[1].init.body).toBeUndefined();
    expect(JSON.parse(calls[2].init.body)).toEqual({ registration_id: "reg1", org_id: 4242, user_id: 77 });
    expect(JSON.parse(calls[3].init.body)).toEqual({ registration_id: "reg1", org_id: 4242, user_id: null });
    expect(calls[5].init.body).toBeUndefined();
  });

  test("falls back to the prefixed key name", async () => {
    delete process.env.CLOUD_INTERNAL_KEY;
    process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY = "prefixed";
    await svc.refreshAll();
    expect(calls[0].init.headers["X-Internal-Key"]).toBe("prefixed");
  });

  test("refuses to call without a key", async () => {
    delete process.env.CLOUD_INTERNAL_KEY;
    await expect(svc.refreshAll()).rejects.toThrow("internal key unset");
    expect(calls).toHaveLength(0);
  });

  test("maps an error answer to AwsMarketplaceApiError with the API's detail", async () => {
    reply = () => new Response(JSON.stringify({ detail: "Registration not found or expired" }), { status: 404 });
    const err = await svc.getRegistration("reg1").catch((e) => e);
    expect(err).toBeInstanceOf(svc.AwsMarketplaceApiError);
    expect(err.status).toBe(404);
    expect(err.message).toBe("Registration not found or expired");
  });

  test("keeps the status line when the error body is not JSON", async () => {
    reply = () => new Response("bad gateway", { status: 502, statusText: "Bad Gateway" });
    const err = await svc.refreshAll().catch((e) => e);
    expect(err.status).toBe(502);
    expect(err.message).toBe("502 Bad Gateway");
  });

  test("keeps the status line when detail is not a string", async () => {
    reply = () => new Response(JSON.stringify({ detail: [{ msg: "field required" }] }), { status: 422, statusText: "Unprocessable" });
    const err = await svc.refreshAll().catch((e) => e);
    expect(err.message).toBe("422 Unprocessable");
  });
});

describe("isAwsBilled", () => {
  test("true when the API says AWS manages the org", async () => {
    reply = () => new Response(JSON.stringify({ managed: true, plan: "pro" }), { status: 200 });
    expect(await svc.isAwsBilled(4242)).toBe(true);
  });

  test("false when it does not", async () => {
    reply = () => new Response(JSON.stringify({ managed: false }), { status: 200 });
    expect(await svc.isAwsBilled(4242)).toBe(false);
  });

  test("fails open when the lookup fails", async () => {
    reply = () => {
      throw new Error("connection refused");
    };
    expect(await svc.isAwsBilled(4242)).toBe(false);
  });
});

describe("secretMatches", () => {
  test("matches only the exact secret", () => {
    expect(svc.secretMatches("abc", "abc")).toBe(true);
    expect(svc.secretMatches("abd", "abc")).toBe(false);
    expect(svc.secretMatches("ab", "abc")).toBe(false);
    expect(svc.secretMatches(null, "abc")).toBe(false);
    expect(svc.secretMatches("abc", undefined)).toBe(false);
    expect(svc.secretMatches("", "")).toBe(false);
  });
});
