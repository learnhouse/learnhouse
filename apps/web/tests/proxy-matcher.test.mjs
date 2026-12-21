// Which paths run proxy.ts at all. PostHog ingestion must not (Next buffers
// the body of every POST the proxy runs for, and PostHog uploads are the bulk
// of them); its static-script rewrite and scanner probes must, the first to
// lose the session cookies, the second for a plain 404 instead of a render.

import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { unstable_doesMiddlewareMatch } from "next/experimental/testing/server";
import { NextRequest } from "next/server";
import { MODES, installMocks } from "./fixtures/proxy-routing-harness.mjs";
import { PROBE_EXTENSIONS, isScannerProbe } from "../lib/routing/scannerProbe.ts";

installMocks({ instance: MODES["multi-saas"] });
const { config, default: proxy } = await import("../proxy.ts");
const runs = (url) => unstable_doesMiddlewareMatch({ config, url, nextConfig: { skipTrailingSlashRedirect: true } });

describe("proxy matcher", () => {
  test("skips PostHog ingestion, Next internals and public files", () => {
    for (const p of [
      "/lhrel/s/", "/lhrel/s/?retry_count=1", "/lhrel/i/v0/e/", "/lhrel/e/", "/lhrel/flags/?v=4", "/lhrel",
      "/lhrel/array/phc_test/config",
      "/_next/static/chunks/main.js", "/_next/image?url=%2Flrn.svg&w=64&q=75",
      "/favicon.ico", "/lrn-text.svg", "/runtime-config.js", "/fonts/x.woff2", "/emails/icons/a.png",
      "/api/v1/courses", "/embed/acme/course/c1/activity/a1",
    ]) {
      expect([p, runs(p)]).toEqual([p, false]);
    }
  });

  test("runs for pages, the relay rewrites, per-org metadata and probes", () => {
    for (const p of [
      "/lhrel/static/array.js", "/lhrel/static/1.458.8/posthog-recorder.js",
      "/", "/courses", "/course/intro", "/dash/courses", "/missing-thing", "/monitoring?o=1",
      "/sitemap.xml", "/robots.txt", "/llms.txt", "/manifest.webmanifest", "/feed.xml",
      "/.env", "/.git/config", "/wp-config.php", "/site.sql", "/backup.zip", "/web.config", "/wp-admin/install.php",
    ]) {
      expect([p, runs(p)]).toEqual([p, true]);
    }
  });

  test("the probe pattern lists the same extensions as scannerProbe.ts", () => {
    const source = readFileSync(new URL("../proxy.ts", import.meta.url), "utf8");
    const literal = source.match(/\\\\\.\(\?:([a-z0-9|]+)\)\)'/);
    expect(literal).not.toBeNull();
    expect(literal[1].split("|")).toEqual([...PROBE_EXTENSIONS]);
  });
});

describe("scanner probes", () => {
  test("match dotfiles, server scripts, backups and other stacks' admin paths", () => {
    for (const p of [
      "/.env", "/.env.production", "/.git/HEAD", "/config/.env", "/laravel/.env", "/.idea/dataSources.xml",
      "/wp-config.php", "/wp-config.php.bak", "/site.sql", "/backup.zip", "/web.config", "/terraform.tfstate",
      "/wp-admin", "/wp-admin/setup-config.php", "/actuator/env", "/_profiler/phpinfo", "/server-status",
    ]) {
      expect([p, isScannerProbe(p)]).toEqual([p, true]);
    }
  });

  test("leave real routes alone", () => {
    for (const p of [
      "/", "/courses", "/course/intro-to-node", "/course/c1/activity/a1", "/community/c1/42-a-thread",
      "/.well-known/oauth-authorization-server", "/.well-known/apple-app-site-association",
      "/llms.txt", "/index.md", "/course/intro.md", "/sitemap.xml", "/feed.json", "/manifest.webmanifest",
      "/abcdef1234567890.txt", "/p/about", "/podcast/p1/feed", "/missing-thing",
    ]) {
      expect([p, isScannerProbe(p)]).toEqual([p, false]);
    }
  });

  test("the proxy answers them with a plain 404 before any tenant lookup", async () => {
    let fetched = 0;
    const realFetch = globalThis.fetch;
    globalThis.fetch = async (...args) => {
      fetched++;
      return realFetch(...args);
    };
    try {
      const res = await proxy(new NextRequest("https://acme.platform.test/.env", { headers: { host: "acme.platform.test" } }));
      expect(res.status).toBe(404);
      expect(res.headers.get("x-middleware-rewrite")).toBeNull();
      expect(await res.text()).toBe("Not Found");
      expect(fetched).toBe(0);
    } finally {
      globalThis.fetch = realFetch;
    }
  });
});
