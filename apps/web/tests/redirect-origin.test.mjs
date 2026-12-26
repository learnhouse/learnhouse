// A path in our own query string must never send the browser to another site.
// "/.//host" and friends only turn into "//host" (another site) once the dot
// segments are resolved, so what matters is where the final Location lands.

import { describe, expect, test } from "bun:test";
import { NextRequest } from "next/server";
import { MODES, installMocks } from "./fixtures/proxy-routing-harness.mjs";

// Loaded before the proxy test swaps the config module for its mock.
const { GET } = await import("../app/api/auth/impersonation/enter/route.ts");

const PAYLOADS = [
  "//evil.example",
  "/.//evil.example",
  "/%2e//evil.example",
  "/a/..//evil.example",
  "/\\evil.example",
  "/./\\evil.example",
  "https://evil.example/x",
];

const HOST = "https://acme.platform.test";

describe("/redirect_from_auth", () => {
  const land = async (next) => {
    installMocks({ instance: MODES["multi-saas"] });
    const { default: proxy } = await import("../proxy.ts");
    const res = await proxy(
      new NextRequest(`${HOST}/redirect_from_auth?next=${encodeURIComponent(next)}`, {
        headers: { host: "acme.platform.test", "user-agent": "Mozilla/5.0", cookie: "LH_session=1" },
      }),
    );
    const location = res.headers.get("location");
    expect(location).toBeTruthy();
    return new URL(location, HOST);
  };

  test("stays on the host for every shape of another site's address", async () => {
    for (const payload of PAYLOADS) {
      const url = await land(payload);
      expect([payload, url.host]).toEqual([payload, "acme.platform.test"]);
    }
  });

  test("still goes to a page of the same host", async () => {
    const url = await land("/course/abc?tab=1#top");
    expect(url.host).toBe("acme.platform.test");
    expect(url.pathname + url.search + url.hash).toBe("/course/abc?tab=1#top");
  });
});

describe("/api/auth/impersonation/enter", () => {
  test("a refusal goes back to a path of the same host", async () => {
    for (const payload of [...PAYLOADS, "/dash"]) {
      const res = await GET(
        new NextRequest(`${HOST}/api/auth/impersonation/enter?org=acme&next=${encodeURIComponent(payload)}`, {
          headers: { host: "acme.platform.test", "sec-fetch-site": "cross-site" },
        }),
      );
      const location = res.headers.get("location");
      expect([payload, location?.startsWith("/"), location?.startsWith("//")]).toEqual([payload, true, false]);
      expect(new URL(location, HOST).host).toBe("acme.platform.test");
    }
  });
});
