// PostHog ingestion (/lhrel) is a route handler, not a rewrite behind the
// proxy: Next buffers the whole body of any POST the proxy runs for, so
// recording uploads were stored in memory before being sent on. The handler
// must strip the session cookies itself and stream the body as it arrives.

import { afterAll, beforeAll, describe, expect, test } from "bun:test";
import http from "node:http";
import { gzipSync } from "node:zlib";

import {
  POSTHOG_INGEST_ORIGIN,
  posthogRelayRequestHeaders,
  posthogRelayTarget,
  relayToPostHog,
} from "../lib/analytics/posthogRelay.ts";

describe("posthogRelayTarget", () => {
  test("keeps the SDK's path, trailing slash and query", () => {
    const t = (p) => posthogRelayTarget(new URL(p, "https://acme.platform.test"))?.toString();
    expect(t("/lhrel/s/?retry_count=1&ip=1")).toBe(`${POSTHOG_INGEST_ORIGIN}/s/?retry_count=1&ip=1`);
    expect(t("/lhrel/i/v0/e/")).toBe(`${POSTHOG_INGEST_ORIGIN}/i/v0/e/`);
    expect(t("/lhrel/flags/?v=4")).toBe(`${POSTHOG_INGEST_ORIGIN}/flags/?v=4`);
    expect(t("/lhrel")).toBe(`${POSTHOG_INGEST_ORIGIN}/`);
  });

  test("never leaves the PostHog host", () => {
    for (const p of ["/lhrel//evil.test/x", "/lhrel///evil.test/s/?a=1", "/lhrel/%2F%2Fevil.test/x"]) {
      const target = posthogRelayTarget(new URL(p, "https://acme.platform.test"));
      expect(target.origin).toBe(POSTHOG_INGEST_ORIGIN);
    }
  });

  test("ignores look-alike paths", () => {
    for (const p of ["/lhrelay", "/course/lhrel", "/"]) {
      expect(posthogRelayTarget(new URL(p, "https://acme.platform.test"))).toBeNull();
    }
  });
});

describe("posthogRelayRequestHeaders", () => {
  test("drops credentials and hop-by-hop headers, sets the target host", () => {
    const incoming = new Headers({
      host: "acme.platform.test",
      cookie: "LH_access=a; LH_refresh=r",
      authorization: "Bearer token",
      connection: "keep-alive",
      "accept-encoding": "gzip, br",
      "content-type": "text/plain",
      "x-forwarded-for": "203.0.113.7",
    });
    const out = posthogRelayRequestHeaders(incoming, new URL("https://eu.i.posthog.com/e/"));
    expect(out.cookie).toBeUndefined();
    expect(out.authorization).toBeUndefined();
    expect(out.connection).toBeUndefined();
    expect(out["accept-encoding"]).toBeUndefined();
    expect(out.host).toBe("eu.i.posthog.com");
    expect(out["x-forwarded-host"]).toBe("acme.platform.test");
    expect(out["x-forwarded-for"]).toBe("203.0.113.7");
    expect(out["content-type"]).toBe("text/plain");
  });
});

describe("relayToPostHog", () => {
  let server;
  let origin;
  let seen;
  // Resolves when the upstream has received the first chunk of the body.
  let firstChunk;

  beforeAll(async () => {
    server = http.createServer((req, res) => {
      const chunks = [];
      seen = { method: req.method, url: req.url, headers: req.headers };
      req.once("data", () => firstChunk?.resolve());
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        seen.body = Buffer.concat(chunks).toString();
        if (req.url.startsWith("/flags/")) {
          const gz = gzipSync(JSON.stringify({ flags: {} }));
          res.writeHead(200, { "content-type": "application/json", "content-encoding": "gzip", "content-length": gz.length });
          res.end(gz);
          return;
        }
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ status: 1 }));
      });
    });
    await new Promise((r) => server.listen(0, "127.0.0.1", r));
    origin = `http://127.0.0.1:${server.address().port}`;
  });

  afterAll(() => server.close());

  test("streams the request body instead of buffering it", async () => {
    firstChunk = Promise.withResolvers();
    const enc = new TextEncoder();
    let second;
    const body = new ReadableStream({
      async start(controller) {
        controller.enqueue(enc.encode("part-1,"));
        // The second half is only sent once the upstream holds the first: a
        // relay that waited for the whole body would hang here.
        second = firstChunk.promise.then(() => {
          controller.enqueue(enc.encode("part-2"));
          controller.close();
        });
      },
    });
    const req = new Request("https://acme.platform.test/lhrel/s/?retry_count=1", {
      method: "POST",
      body,
      duplex: "half",
      headers: { cookie: "LH_access=a", authorization: "Bearer t", "content-type": "text/plain" },
    });
    const res = await Promise.race([
      relayToPostHog(req, origin),
      new Promise((_, reject) => setTimeout(() => reject(new Error("relay buffered the body")), 3000)),
    ]);
    await second;
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ status: 1 });
    expect(seen.method).toBe("POST");
    expect(seen.url).toBe("/s/?retry_count=1");
    expect(seen.body).toBe("part-1,part-2");
    expect(seen.headers.cookie).toBeUndefined();
    expect(seen.headers.authorization).toBeUndefined();
    expect(seen.headers["x-forwarded-host"]).toBe("acme.platform.test");
  });

  test("decodes a compressed answer: Next drops content-encoding from handler responses", async () => {
    const res = await relayToPostHog(
      new Request("https://acme.platform.test/lhrel/flags/?v=4", { headers: { "accept-encoding": "gzip" } }),
      origin,
    );
    expect(res.status).toBe(200);
    expect(res.headers.get("content-encoding")).toBeNull();
    expect(res.headers.get("content-length")).toBeNull();
    expect(await res.json()).toEqual({ flags: {} });
    expect(seen.url).toBe("/flags/?v=4");
    expect(seen.headers["accept-encoding"]).toBeUndefined();
  });

  test("answers 502 when PostHog can't be reached", async () => {
    const res = await relayToPostHog(new Request("https://acme.platform.test/lhrel/e/"), "http://127.0.0.1:1");
    expect(res.status).toBe(502);
  });
});
