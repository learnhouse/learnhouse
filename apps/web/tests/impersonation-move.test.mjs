import { describe, expect, test } from "bun:test";

const { impersonationMoveRedirect, enterUrl, safeNext, ENTER_PATH } = await import("../lib/auth/impersonationEntry.ts");
const { impersonationClaims } = await import("../lib/auth/impersonationToken.ts");

const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString("base64url");
const jwt = (payload) => `${b64({ alg: "HS256", typ: "JWT" })}.${b64(payload)}.sig`;

const load = (over = {}) => ({
  pageSlug: "igual",
  pathname: "/course/abc",
  search: "?tab=2",
  method: "GET",
  dest: "document",
  mode: "navigate",
  rsc: false,
  claims: { orgSlug: "iskme", scope: "platform" },
  skipSlug: null,
  ...over,
});

describe("moving an impersonation to the org being opened", () => {
  test("a page load of another org goes through the enter route and back", () => {
    const url = impersonationMoveRedirect(load());
    expect(url.startsWith(`${ENTER_PATH}?`)).toBe(true);
    const params = new URLSearchParams(url.split("?")[1]);
    expect(params.get("org")).toBe("igual");
    expect(params.get("next")).toBe("/course/abc?tab=2");
  });

  test("the same org, no token or an old token without its org stay put", () => {
    expect(impersonationMoveRedirect(load({ pageSlug: "iskme" }))).toBeNull();
    expect(impersonationMoveRedirect(load({ claims: null }))).toBeNull();
    expect(impersonationMoveRedirect(load({ claims: { orgSlug: null, scope: "platform" } }))).toBeNull();
    expect(impersonationMoveRedirect(load({ pageSlug: null }))).toBeNull();
  });

  test("an admin's view-as never follows them into another org", () => {
    expect(impersonationMoveRedirect(load({ claims: { orgSlug: "iskme", scope: "org" } }))).toBeNull();
  });

  test("only a real page load moves it, never a client navigation or a fetch", () => {
    expect(impersonationMoveRedirect(load({ rsc: true }))).toBeNull();
    expect(impersonationMoveRedirect(load({ method: "POST" }))).toBeNull();
    expect(impersonationMoveRedirect(load({ dest: "empty", mode: "cors" }))).toBeNull();
    expect(impersonationMoveRedirect(load({ dest: "iframe" }))).toBeNull();
    // Browsers without fetch metadata still move.
    expect(impersonationMoveRedirect(load({ dest: null, mode: null }))).not.toBeNull();
  });

  test("auth pages, the console and a failed move in the last minute stay put", () => {
    expect(impersonationMoveRedirect(load({ pathname: "/login" }))).toBeNull();
    expect(impersonationMoveRedirect(load({ pathname: "/backoffice/organizations/2" }))).toBeNull();
    expect(impersonationMoveRedirect(load({ skipSlug: "igual" }))).toBeNull();
    expect(impersonationMoveRedirect(load({ skipSlug: "acme" }))).not.toBeNull();
  });

  test("next is always a path on this site", () => {
    expect(safeNext("/dash?x=1")).toBe("/dash?x=1");
    expect(safeNext("https://evil.example/")).toBe("/");
    expect(safeNext("//evil.example/")).toBe("/");
    expect(safeNext("/\\evil.example")).toBe("/");
    expect(safeNext("/api/auth/impersonation/enter?org=x")).toBe("/");
    expect(safeNext(null)).toBe("/");
    expect(safeNext("/\t/evil.example")).toBe("/");
    expect(safeNext("/\n/evil.example")).toBe("/");
    expect(safeNext("/a b")).toBe("/");
    expect(enterUrl("acme", "//evil")).toBe(`${ENTER_PATH}?org=acme&next=%2F`);
  });
});

describe("impersonation claims", () => {
  test("reads the session, org and scope", () => {
    const token = jwt({ purpose: "impersonation", imp: { sid: "imp_1", org: 3, os: "igual", sc: "platform" } });
    expect(impersonationClaims(token)).toEqual({ sessionId: "imp_1", orgId: 3, orgSlug: "igual", scope: "platform" });
  });

  test("older tokens have no slug; scope defaults to platform", () => {
    const token = jwt({ purpose: "impersonation", imp: { sid: "imp_1", org: 3 } });
    expect(impersonationClaims(token)).toEqual({ sessionId: "imp_1", orgId: 3, orgSlug: null, scope: "platform" });
  });

  test("anything else is not an impersonation", () => {
    expect(impersonationClaims(jwt({ purpose: "session" }))).toBeNull();
    expect(impersonationClaims(jwt({ purpose: "impersonation" }))).toBeNull();
    expect(impersonationClaims("garbage")).toBeNull();
    expect(impersonationClaims(null)).toBeNull();
  });
});
