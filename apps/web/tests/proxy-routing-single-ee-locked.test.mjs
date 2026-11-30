// Every routing answer of proxy.ts for the "single-ee-locked" matrix must match what proxy.ts
// answered before its decisions moved to lib/routing/decideRoute.ts
// (tests/fixtures/proxy-routing.json). A diff here is a routing change: if it
// is intended, regenerate the fixture and say so in the PR.

import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { NextRequest } from "next/server";
import { MODES, digest, installMocks, runMatrix } from "./fixtures/proxy-routing-harness.mjs";

const expected = JSON.parse(readFileSync(new URL("./fixtures/proxy-routing.json", import.meta.url), "utf8"));

test("proxy routing is unchanged (single-ee-locked)", async () => {
  installMocks({ instance: MODES["single-ee-locked"] });
  const { default: proxy } = await import("../proxy.ts");
  const answers = await runMatrix(proxy, NextRequest, "single-ee-locked");
  const changed = [];
  for (const [key, answer] of Object.entries(answers)) {
    if ((await digest(answer)) !== expected[key]) changed.push([key, answer]);
  }
  if (changed.length) console.error(JSON.stringify(changed.slice(0, 10), null, 1));
  expect(changed.map(([key]) => key)).toEqual([]);
  expect(Object.keys(answers).length).toBeGreaterThan(100);
}, 120000);
