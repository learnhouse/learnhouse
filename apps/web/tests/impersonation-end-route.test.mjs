// Ending from a tab ends that tab's session only. The cookie is shared by every
// org tab, so after another tab moved the impersonation, an old tab's end must
// leave the new session (and its cookie) alone.

import { beforeEach, describe, expect, mock, test } from "bun:test";
import { NextRequest } from "next/server";

const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString("base64url");
const jwt = (payload) => `${b64({ alg: "HS256", typ: "JWT" })}.${b64(payload)}.sig`;
const exp = Math.floor(Date.now() / 1000) + 3600;
const token = jwt({ purpose: "impersonation", exp, imp: { sid: "imp_b", org: 3, os: "igual", sc: "platform" } });

mock.module("next/headers", () => ({
  cookies: async () => ({ get: (name) => (name === "LH_imp" ? { name, value: token } : undefined) }),
}));

const backend = [];
globalThis.fetch = async (url) => {
  backend.push(String(url));
  return new Response(JSON.stringify({ return_url: "/backoffice/organizations/3" }), { status: 200 });
};

const { DELETE } = await import("../app/api/auth/impersonation/route.ts");
const end = (query) =>
  DELETE(new NextRequest(`https://iskme.example.com/api/auth/impersonation${query}`, {
    method: "DELETE",
    headers: { host: "iskme.example.com", "sec-fetch-site": "same-origin" },
  }));

beforeEach(() => {
  backend.length = 0;
});

describe("ending an impersonation from a tab", () => {
  test("another session in the cookie: nothing ends, the tab learns where it went", async () => {
    const res = await end("?sid=imp_a");
    expect(await res.json()).toEqual({ ended: false, moved: true, session_id: "imp_b", org_slug: "igual" });
    expect(backend).toEqual([]);
    expect(res.headers.getSetCookie().some((c) => c.startsWith("LH_imp="))).toBe(false);
  });

  test("its own session: ended on the server and the cookie cleared", async () => {
    const res = await end("?sid=imp_b");
    expect((await res.json()).ended).toBe(true);
    expect(backend.some((u) => u.endsWith("/api/v1/auth/impersonation/end"))).toBe(true);
    expect(res.headers.getSetCookie().some((c) => c.startsWith("LH_imp=;"))).toBe(true);
  });

  test("no session named (the console's End): ends what the cookie holds", async () => {
    const res = await end("");
    expect((await res.json()).ended).toBe(true);
    expect(backend.length).toBe(1);
  });
});
