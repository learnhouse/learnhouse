// The impersonation cookie must stay shared by every org of a multi-org
// deployment: the move to another org can't leave a host-only copy behind, and
// can't clear the shared one the other org tabs run on.

import { describe, expect, test } from "bun:test";
import { NextRequest, NextResponse } from "next/server";
import { MODES, installMocks } from "./fixtures/proxy-routing-harness.mjs";

// Loaded before the proxy test swaps the config module for its mock.
const { setCookie } = await import("../app/api/auth/impersonation/_lib.ts");

const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString("base64url");
const jwt = (payload) => `${b64({ alg: "HS256", typ: "JWT" })}.${b64(payload)}.sig`;
const exp = Math.floor(Date.now() / 1000) + 3600;
const impToken = jwt({ purpose: "impersonation", exp, imp: { sid: "imp_a", org: 1, os: "other", sc: "platform" } });

describe("moving to an org host this browser never opened", () => {
  test("the redirect to the entry route carries the host's tenancy cookies", async () => {
    installMocks({ instance: MODES["multi-saas"] });
    const { default: proxy } = await import("../proxy.ts");
    const req = new NextRequest("https://acme.platform.test/dash", {
      headers: {
        host: "acme.platform.test",
        "user-agent": "Mozilla/5.0",
        "sec-fetch-dest": "document",
        "sec-fetch-mode": "navigate",
        cookie: `LH_imp=${impToken}`,
      },
    });
    const res = await proxy(req);
    expect([302, 303, 307]).toContain(res.status);
    expect(res.headers.get("location")).toContain("/api/auth/impersonation/enter?org=acme");
    const cookies = res.headers.getSetCookie();
    expect(cookies.some((c) => c.startsWith("LH_tenancy=multi"))).toBe(true);
    expect(cookies.some((c) => c.startsWith("LH_top_domain=platform.test"))).toBe(true);
  });
});

describe("writing the impersonation cookie", () => {
  const write = (cookie) => {
    process.env.NEXT_PUBLIC_LEARNHOUSE_DOMAIN = "platform.test";
    process.env.NEXT_PUBLIC_LEARNHOUSE_TOP_DOMAIN = "platform.test";
    const req = new NextRequest("https://acme.platform.test/api/auth/impersonation/enter", {
      headers: { host: "acme.platform.test", ...(cookie ? { cookie } : {}) },
    });
    const res = new NextResponse(null, { status: 303 });
    setCookie(res, req, impToken);
    return res.headers.getSetCookie();
  };
  const sharedClear = (cookies) => cookies.some((c) => c.startsWith("LH_imp=;") && /Domain=\.platform\.test/i.test(c));

  test("multi-org: shared across subdomains, and the host-only copy goes", () => {
    const cookies = write("LH_tenancy=multi");
    expect(cookies.some((c) => c.startsWith(`LH_imp=${impToken}`) && /Domain=\.?platform\.test/i.test(c))).toBe(true);
    expect(cookies.some((c) => c.startsWith("LH_imp=;") && !/Domain=/i.test(c))).toBe(true);
  });

  test("tenancy not known yet: never clears the shared cookie", () => {
    expect(sharedClear(write(""))).toBe(false);
  });

  test("single-org: the stale shared copy goes", () => {
    expect(sharedClear(write("LH_tenancy=single"))).toBe(true);
  });
});
