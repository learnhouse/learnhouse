// The SaaS-only anti-abuse gates (Turnstile, disposable-email) key off
// isSaaSMode(). It must come from the backend, never from the client-settable
// LH_mode cookie. All fixtures are synthetic.

import { describe, expect, mock, setSystemTime, test } from "bun:test";

mock.module("server-only", () => ({}));

mock.module("next/headers", () => ({
  cookies: async () => ({ get: (name) => (name === "LH_mode" ? { value: "oss" } : undefined) }),
  headers: async () => new Headers(),
}));

let answer = "saas";
mock.module("@lib/eeGate", () => ({
  fetchInstanceMode: async () => answer,
}));

const { getInstanceMode, isSaaSMode } = await import("../lib/saas.ts");

describe("isSaaSMode", () => {
  test("ignores a forged LH_mode=oss cookie", async () => {
    expect(await isSaaSMode()).toBe(true);
  });
});

describe("getInstanceMode", () => {
  test("a failed lookup keeps the last answer instead of falling back to oss", async () => {
    expect(await getInstanceMode()).toBe("saas");
    const start = Date.now();
    try {
      setSystemTime(new Date(start + 5 * 60 * 1000));
      answer = null;
      expect(await getInstanceMode()).toBe("saas");
      answer = "ee";
      expect(await getInstanceMode()).toBe("ee");
    } finally {
      answer = "saas";
      setSystemTime();
    }
  });
});
