// The first-load JS budget covers the routes learners and admins hit most, and
// every one of them has a budget entry (a route without one is never checked).

import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";

const budget = JSON.parse(readFileSync(new URL("../scripts/js-budget.json", import.meta.url), "utf8"));
const { TRACKED_ROUTES } = await import("../scripts/check-js-budget.mjs");

describe("first-load JS budget", () => {
  test("every tracked route has a budget", () => {
    for (const route of TRACKED_ROUTES) expect(budget[route]).toBeGreaterThan(0);
  });

  test("budgets stay in a sane range (KB gzip)", () => {
    for (const kb of Object.values(budget)) {
      expect(kb).toBeGreaterThan(100);
      expect(kb).toBeLessThan(3000);
    }
  });
});
