// The visitor's address reaches the API signed, so a proxy between the two
// servers can't replace it. All fixtures are synthetic.

import { afterAll, afterEach, beforeEach, describe, expect, mock, test } from "bun:test";
import { NextRequest } from "next/server";

mock.module("server-only", () => ({}));
mock.module("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));
mock.module("@services/config/config", () => ({
  getConfig: () => "http://api.test",
  getServerBackendUrl: () => "http://api.test",
  getServerAPIUrl: () => "http://api.test/api/v1/",
}));
mock.module("@lib/saas", () => ({
  isSaaSMode: async () => false,
  getCustomDomainOrgId: async () => null,
}));

const backendCalls = [];
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  backendCalls.push({ url: String(url), headers: new Headers(init?.headers) });
  return Response.json({ id: 1 });
};
afterAll(() => {
  globalThis.fetch = realFetch;
});

const { CLIENT_ADDRESS_HEADER, signedClientAddress } = await import("../lib/auth/clientAddress.ts");
const auth = await import("../app/api/auth/[...path]/route.ts");
const signup = await import("../app/api/signup/route.ts");
const v1 = await import("../app/api/v1/[...path]/route.ts");

const KEYS = ["CLOUD_INTERNAL_KEY", "LEARNHOUSE_CLOUD_INTERNAL_KEY"];
const saved = Object.fromEntries(KEYS.map((name) => [name, process.env[name]]));

beforeEach(() => {
  backendCalls.length = 0;
  for (const name of KEYS) delete process.env[name];
  process.env.CLOUD_INTERNAL_KEY = "test-shared-key";
});
afterEach(() => {
  for (const name of KEYS) {
    if (saved[name] === undefined) delete process.env[name];
    else process.env[name] = saved[name];
  }
});

const post = (path, headers, body) =>
  new NextRequest(`https://org.example.test${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", host: "org.example.test", ...headers },
    body: JSON.stringify(body),
  });

const payloadOf = (value) => JSON.parse(Buffer.from(value.split(".")[0], "base64url").toString("utf8"));

describe("signedClientAddress", () => {
  // The same value is checked by the API in
  // apps/api/src/tests/security/test_signed_client_address.py.
  test("matches the value the API is tested against", () => {
    const headers = new Headers({ "x-forwarded-for": "8.8.4.4", "x-real-ip": "8.8.4.4" });
    expect(signedClientAddress(headers, 1_800_000_000_000)[CLIENT_ADDRESS_HEADER]).toBe("eyJmb3J3YXJkZWRGb3IiOiI4LjguNC40IiwicmVhbElwIjoiOC44LjQuNCIsImlhdCI6MTgwMDAwMDAwMDAwMH0.5bR_NBw66zlB_-6e5f6H1xwDWN7QtXsrzfLxlDuaxog");
  });

  test("accepts either name of the shared key", () => {
    const headers = new Headers({ "x-real-ip": "8.8.4.4" });
    const first = signedClientAddress(headers, 1);
    delete process.env.CLOUD_INTERNAL_KEY;
    process.env.LEARNHOUSE_CLOUD_INTERNAL_KEY = "test-shared-key";
    expect(signedClientAddress(headers, 1)).toEqual(first);
  });

  test("sends nothing without a key or an address", () => {
    expect(signedClientAddress(new Headers())).toEqual({});
    delete process.env.CLOUD_INTERNAL_KEY;
    expect(signedClientAddress(new Headers({ "x-real-ip": "8.8.4.4" }))).toEqual({});
  });
});

describe("routes that call the API for a visitor", () => {
  const calls = {
    "sign-in": (headers) => auth.POST(post("/api/auth/login", headers, { email: "a@example.test" })),
    "Google sign-in": (headers) => auth.POST(post("/api/auth/oauth", headers, { provider: "google" })),
    "sign-out": (headers) => auth.POST(post("/api/auth/logout", headers, {})),
    signup: (headers) =>
      signup.POST(post("/api/signup", headers, { email: "a@example.test", password: "x", username: "a" })),
    "API proxy": (headers) => v1.POST(post("/api/v1/auth/login", headers, {})),
  };

  for (const [name, call] of Object.entries(calls)) {
    test(`${name} sends the signed address`, async () => {
      await call({ "x-forwarded-for": "8.8.4.4", "x-real-ip": "8.8.4.4" });
      expect(backendCalls).toHaveLength(1);
      const { headers } = backendCalls[0];
      expect(payloadOf(headers.get(CLIENT_ADDRESS_HEADER))).toMatchObject({
        forwardedFor: "8.8.4.4",
        realIp: "8.8.4.4",
      });
      expect(headers.get("x-forwarded-for")).toBe("8.8.4.4");
    });

    test(`${name} never passes on the visitor's own copy as ours`, async () => {
      await call({ "x-forwarded-for": "8.8.4.4", [CLIENT_ADDRESS_HEADER]: "faked.value" });
      const sent = backendCalls[0].headers.get(CLIENT_ADDRESS_HEADER);
      expect(payloadOf(sent).forwardedFor).toBe("8.8.4.4");
    });
  }
});
