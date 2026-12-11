// AWS Marketplace is an Enterprise integration. The open-source build resolves
// @ee/* to ee-stub: its routes and setup page 404, and no org counts as AWS
// billed, so card checkout and the nightly reconcile behave as before.

import { describe, expect, mock, test } from "bun:test";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dir, "..");

class NotFound extends Error {}
mock.module("next/navigation", () => ({ notFound: () => { throw new NotFound("NEXT_NOT_FOUND"); } }));

const ROUTES = {
  "app/api/billing/aws-marketplace/route.ts": "app/api/billing/aws-marketplace/route.ts",
  "app/api/billing/aws-marketplace/events/route.ts": "app/api/billing/aws-marketplace/events/route.ts",
  "app/api/billing/aws-marketplace/link/route.ts": "app/api/billing/aws-marketplace/link/route.ts",
  "app/api/billing/aws-marketplace/registration/route.ts": "app/api/billing/aws-marketplace/registration/route.ts",
  "app/(hub)/aws-marketplace/page.tsx": "app/aws-marketplace/page.tsx",
  "app/api/billing/checkout/route.ts": "services/billing/awsMarketplace.ts",
  "app/api/billing/switch/route.ts": "services/billing/awsMarketplace.ts",
  "app/api/billing/cron/reconcile/route.ts": "services/billing/awsMarketplace.ts",
};

describe("AWS Marketplace in the OSS build", () => {
  test("every EE module the app imports has a stub", () => {
    for (const [file, mod] of Object.entries(ROUTES)) {
      expect(readFileSync(join(WEB, file), "utf8")).toContain(`@ee/${mod.replace(/\.tsx?$/, "")}`);
      expect(existsSync(join(WEB, "ee-stub", mod))).toBe(true);
    }
  });

  test("the routes 404", async () => {
    const landing = await import("../ee-stub/app/api/billing/aws-marketplace/route.ts");
    const events = await import("../ee-stub/app/api/billing/aws-marketplace/events/route.ts");
    const link = await import("../ee-stub/app/api/billing/aws-marketplace/link/route.ts");
    const registration = await import("../ee-stub/app/api/billing/aws-marketplace/registration/route.ts");
    for (const handler of [landing.GET, landing.POST, events.POST, link.POST, registration.GET]) {
      expect((await handler()).status).toBe(404);
    }
  });

  test("the setup page 404s", async () => {
    const { default: Page } = await import("../ee-stub/app/aws-marketplace/page.tsx");
    expect(() => Page()).toThrow(NotFound);
  });

  test("no org is billed through AWS and there is nothing to refresh", async () => {
    const svc = await import("../ee-stub/services/billing/awsMarketplace.ts");
    expect(await svc.isAwsBilled(1)).toBe(false);
    expect(await svc.refreshAll()).toBeNull();
    expect(await svc.getOrgAwsBilling(1)).toEqual({ managed: false });
    expect(svc.secretMatches("a", "a")).toBe(false);
    for (const call of [
      () => svc.resolveRegistration("t"),
      () => svc.getRegistration("r"),
      () => svc.linkRegistration("r", 1),
      () => svc.forwardEvent({}),
    ]) {
      await expect(call()).rejects.toBeInstanceOf(svc.AwsMarketplaceApiError);
    }
  });
});
