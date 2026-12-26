// Dashboard pages render the 404 page for an org slug that doesn't exist (a
// bot or a stale link) instead of throwing "Organization not found" during the
// server render. Real API failures must still surface as errors.
//
// All fixtures are synthetic.

import { beforeEach, describe, expect, mock, test } from "bun:test";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

mock.module("server-only", () => ({}));

const NOT_FOUND = new Error("NEXT_NOT_FOUND");
mock.module("next/navigation", () => ({
  notFound: () => {
    throw NOT_FOUND;
  },
}));

let lookup = async () => ({ id: 7, name: "Academy" });
mock.module("@services/organizations/orgs", () => ({
  getOrganizationContextInfo: (...args) => lookup(...args),
}));

const DASH = resolve(import.meta.dir, "../app/orgs/[orgslug]/dash");
mock.module(join(DASH, "podcasts/client.tsx"), () => ({ default: () => null }));

const page = await import(join(DASH, "podcasts/page.tsx"));

const apiError = (status, message) => Object.assign(new Error(message), { status });
const props = () => ({ params: Promise.resolve({ orgslug: "nope" }), searchParams: Promise.resolve({}) });

beforeEach(() => {
  lookup = async () => ({ id: 7, name: "Academy" });
});

describe("dash/podcasts with an unknown org", () => {
  test("metadata and page both render the 404 page", async () => {
    lookup = async () => {
      throw apiError(404, "Organization not found");
    };
    await expect(page.generateMetadata(props())).rejects.toBe(NOT_FOUND);
    await expect(page.default(props())).rejects.toBe(NOT_FOUND);
  });

  test("an API outage is still an error, not a 404", async () => {
    const outage = apiError(503, "Service Unavailable");
    lookup = async () => {
      throw outage;
    };
    await expect(page.generateMetadata(props())).rejects.toBe(outage);
    await expect(page.default(props())).rejects.toBe(outage);
  });

  test("an existing org renders as before", async () => {
    const meta = await page.generateMetadata(props());
    expect(meta.title).toBe("Podcasts | Academy");
    const el = await page.default(props());
    expect(el.props).toEqual({ orgslug: "nope", org_id: 7 });
  });
});

describe("dashboard server routes", () => {
  const serverFiles = (dir) =>
    readdirSync(dir).flatMap((name) => {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) return serverFiles(path);
      if (!/^(page|layout)\.tsx$/.test(name)) return [];
      return /^\s*['"]use client['"]/.test(readFileSync(path, "utf8")) ? [] : [path];
    });

  test("look the org up through getOrgOr404", () => {
    const offenders = serverFiles(DASH).filter((path) =>
      /\bgetOrganizationContextInfo\b/.test(readFileSync(path, "utf8")),
    );
    expect(offenders).toEqual([]);
  });
});
