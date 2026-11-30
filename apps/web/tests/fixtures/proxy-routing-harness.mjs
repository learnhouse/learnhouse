// Shared harness for tests/proxy-routing.test.mjs: a matrix of requests across
// tenancy modes, hosts, paths and cookies, and a stable serialization of what
// proxy() answers. The expected answers in proxy-routing.json were recorded
// from proxy.ts before its decisions moved to lib/routing/decideRoute.ts.
// All hosts and data are synthetic.

import { mock } from "bun:test";

export const MODES = {
  "single-oss": {
    tenancy: "single", mode: "oss", default_org_slug: "default",
    frontend_domain: "localhost:3000", top_domain: "localhost", multi_org_enabled: false,
  },
  "single-ee-locked": {
    tenancy: "single", mode: "ee", default_org_slug: "default",
    frontend_domain: "school.test", top_domain: "school.test", multi_org_enabled: false, license_locked: true,
  },
  "multi-saas": {
    tenancy: "multi", mode: "saas", default_org_slug: "default",
    frontend_domain: "platform.test", top_domain: "platform.test", multi_org_enabled: true,
  },
  "multi-ee-localhost": {
    tenancy: "multi", mode: "ee", default_org_slug: "default",
    frontend_domain: "localhost:3000", top_domain: "localhost", multi_org_enabled: true,
  },
};

export const HOSTS = {
  "single-oss": ["localhost:3000", "school.test"],
  "single-ee-locked": ["school.test"],
  "multi-saas": ["platform.test", "app.platform.test", "acme.platform.test", "learn.acme.test", "admin.platform.test", "down.acme.test"],
  "multi-ee-localhost": ["localhost:3000", "acme.localhost:3000"],
};

export const PATHS = [
  "/", "/Login", "/login", "/login?mfa_token=abc", "/signup", "/signup?inviteCode=X1", "/signup?invite=tok",
  "/forgot", "/reset?token=t", "/verify-email",
  "/home", "/home/", "/account", "/account/general", "/billing", "/billing?org=acme", "/new",
  "/organizations", "/subscriptions",
  "/dashboard", "/dashboard/acme/plan", "/dashboard/new/plan", "/dashboard/new", "/dashboard/account/security",
  "/dashboard/subscriptions?checkout=cancelled", "/dashboard/acme/plan?session_id=cs_1",
  "/admin", "/admin/users", "/backoffice", "/backoffice/organizations?page=2",
  "/auth/sso/okta", "/auth/callback/google?code=1", "/auth/token-exchange?t=1", "/oauth/consent", "/oauth/approve",
  "/auth/magic?token=m1",
  "/course/abc/activity/def/edit", "/board/b1?x=1", "/editor/playground/p1",
  "/payments/stripe/connect/oauth?code=c&state=s", "/health", "/healthz",
  "/redirect_from_auth?next=%2Fcourses%3Fq%3D1&ok=1", "/redirect_from_auth?next=%2F%2Fevil.example",
  "/redirect_from_auth", "/redirect_from_auth?next=https%3A%2F%2Fevil.example%2Fx",
  "/course/c1/updates/feed", "/sitemap.xml", "/sitemap.xml?page=2", "/robots.txt",
  "/feed.xml", "/rss.xml", "/llms.txt", "/llms-full.txt", "/manifest.webmanifest", "/index.md",
  "/abcdef1234567890.txt",
  "/courses", "/courses?page=2", "/course/c1", "/course/course_legacyuuid", "/community/thread_old",
  "/podcast/p1/feed", "/search?q=react", "/missing-thing", "/lhrel/e/?ip=1", "/monitoring?o=1",
];

export const COOKIES = ["", "LH_session=1", "LH_session=1; LH_org=other; LH_custom_domain=evil.example"];

export function installMocks(state) {
  mock.module("./services/config/config", () => ({ getAPIUrl: () => "http://api.test/" }));
  mock.module("@services/config/config", () => ({ getAPIUrl: () => "http://api.test/" }));
  mock.module("@ee/services/tenancy/resolveMulti.middleware", () => ({
    resolveMultiFromRequest: async (req) => {
      const host = (req.headers.get("host") || "").split(":")[0];
      if (host === "down.acme.test") {
        const err = new Error("custom domain lookup failed");
        err.name = "TenantUnavailableError";
        throw err;
      }
      if (host === "learn.acme.test") return { slug: "acme", source: "custom-domain", customDomain: host };
      if (host === "acme.platform.test" || host === "acme.localhost") return { slug: "acme", source: "subdomain" };
      return { slug: state.instance.default_org_slug, source: "default" };
    },
    isCustomDomain: (host) => ["learn.acme.test", "down.acme.test"].includes((host || "").split(":")[0]),
    extractOrgSubdomain: (host) => {
      const h = (host || "").split(":")[0];
      if (h === "acme.platform.test" || h === "acme.localhost") return "acme";
      if (h === "admin.platform.test") return null; // reserved, filtered out by the real helper
      return null;
    },
  }));
  mock.module("./lib/seo/legacyRedirect", () => ({
    threadRedirect: async (_api, slug, pathname) =>
      pathname === "/community/thread_old" ? `/community/c1/42-old-thread-${slug}` : null,
    landingDecision: async (_api, slug, pathname) => {
      if (pathname === "/course/course_legacyuuid") return { redirect: `/course/${slug}-intro` };
      if (pathname === "/missing-thing") return { notFound: true };
      return null;
    },
    matchLanding: () => null,
    clearLandingCache: () => {},
  }));
  globalThis.fetch = async (url) => {
    if (String(url).includes("instance/info")) {
      return new Response(JSON.stringify(state.instance), { status: 200, headers: { "content-type": "application/json" } });
    }
    return new Response("{}", { status: 404 });
  };
}

const KEEP_HEADERS = /^(location|x-middleware-rewrite|x-middleware-next|x-middleware-override-headers|x-middleware-request-(x-lh-|x-.*-orgslug|x-seo-params|cookie|authorization)|x-robots-tag|cache-control|content-type|retry-after|x-custom-domain|x-lh-org)/i;

export async function serialize(res) {
  const headers = {};
  for (const [k, v] of res.headers.entries()) {
    if (k === "set-cookie") continue;
    if (KEEP_HEADERS.test(k)) headers[k] = k === "x-middleware-override-headers" ? v.split(",").sort().join(",") : v;
  }
  const cookies = (res.headers.getSetCookie?.() ?? []).slice().sort();
  const isPassThrough = headers["x-middleware-rewrite"] || headers["x-middleware-next"] || headers.location;
  const body = isPassThrough ? undefined : await res.text();
  return { status: res.status, headers, cookies, ...(body ? { body } : {}) };
}

export async function runMatrix(proxy, NextRequest, mode) {
  const out = {};
  for (const host of HOSTS[mode]) {
    for (const path of PATHS) {
      for (const cookie of COOKIES) {
        const key = `${mode} ${host} ${path} [${cookie}]`;
        const proto = host.startsWith("localhost") || host.endsWith("localhost:3000") ? "http" : "https";
        const req = new NextRequest(`${proto}://${host}${path}`, {
          headers: {
            host,
            "user-agent": "Mozilla/5.0",
            // Must never reach the destination as trusted context.
            "x-lh-org": "spoofed",
            "x-sitemap-orgslug": "spoofed",
            ...(cookie ? { cookie } : {}),
          },
        });
        try {
          out[key] = await serialize(await proxy(req));
        } catch (err) {
          out[key] = { error: String(err?.message || err) };
        }
      }
    }
  }
  return out;
}

/** sha256 (first 12 hex) of a serialized answer, as stored in proxy-routing.json. */
export async function digest(answer) {
  const sorted = (v) =>
    Array.isArray(v) ? v.map(sorted) : v && typeof v === "object"
      ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sorted(v[k])]))
      : v;
  const data = new TextEncoder().encode(JSON.stringify(sorted(answer)));
  const hash = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 12);
}
