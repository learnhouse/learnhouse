// Without the Enterprise Edition the API keeps no former addresses: the
// moved lookup answers 404 (or the API is down) and every org address is
// served as it is.

import { beforeEach, describe, expect, test } from "bun:test";
import { clearOrgMovedCache, orgMovedTarget } from "../lib/routing/orgMoved.ts";

describe("orgMovedTarget without former addresses", () => {
  beforeEach(() => clearOrgMovedCache());

  test("404 means not moved, and is cached", async () => {
    let calls = 0;
    const notFound = async () => (calls++, new Response("{}", { status: 404 }));
    expect(await orgMovedTarget("http://api/", "current", notFound, 0)).toBe(null);
    expect(await orgMovedTarget("http://api/", "current", notFound, 10)).toBe(null);
    expect(calls).toBe(1);
  });

  test("an unreachable or refusing API means not moved", async () => {
    const down = async () => {
      throw new Error("down");
    };
    expect(await orgMovedTarget("http://api/", "other", down, 0)).toBe(null);
    const unavailable = async () => new Response("{}", { status: 503 });
    expect(await orgMovedTarget("http://api/", "another", unavailable, 0)).toBe(null);
  });
});
