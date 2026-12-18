// Feature grants: staff give an org one feature beyond its plan. On SaaS the
// API reports the grant in resolved_features (`available: true`, plus
// `granted: true`). Gates that read `available` honour it as is; the helpers
// below cover the surfaces that used to decide by plan name only. Self-hosted
// deployments send none of these keys, so every rule must fall back to the
// plan comparison unchanged when a key is absent.

import { describe, expect, mock, test } from "bun:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { resolveGateReason } from "../lib/features/gateReason.ts";
import {
  ADVANCED_ANALYTICS_KEYS,
  getResolvedFeatures,
  isResolvedFeatureAvailable,
  planOrGrantAllows,
  shouldShowPlanBadge,
} from "../lib/features/featureGrants.ts";

const granted = (extra = {}) => ({
  enabled: true,
  available: true,
  granted: true,
  required_plan: "pro",
  ...extra,
});

describe("resolveGateReason with a granted feature", () => {
  test("a Standard org granted API access is not gated", () => {
    const result = resolveGateReason({
      resolved: granted(),
      catalogPlan: "pro",
      currentPlan: "standard",
      orgLoaded: true,
    });

    expect(result.reason).toBeUndefined();
    expect(result.meetsPlan).toBe(true);
    expect(result.enabled).toBe(true);
  });

  test("without the key the catalog tier still gates (unchanged fallback)", () => {
    const result = resolveGateReason({
      resolved: undefined,
      catalogPlan: "pro",
      currentPlan: "standard",
      orgLoaded: true,
    });

    expect(result.reason).toBe("plan");
    expect(result.requiredPlan).toBe("pro");
    expect(result.meetsPlan).toBe(false);
  });

  test("a granted feature the org switched off reads as disabled, not as an upgrade", () => {
    const result = resolveGateReason({
      resolved: granted({ enabled: false, disabled_by: "org" }),
      catalogPlan: "pro",
      currentPlan: "standard",
      orgLoaded: true,
    });

    expect(result.reason).toBe("disabled");
    expect(result.disabledBy).toBe("org");
    expect(result.meetsPlan).toBe(true);
  });

  test("a revoked grant (available false) gates by plan again", () => {
    const result = resolveGateReason({
      resolved: { enabled: false, available: false, required_plan: "pro", upgrade_plan: "pro" },
      catalogPlan: "pro",
      currentPlan: "standard",
      orgLoaded: true,
    });

    expect(result.reason).toBe("plan");
    expect(result.requiredPlan).toBe("pro");
  });
});

describe("isResolvedFeatureAvailable", () => {
  test("true only for an explicit available: true", () => {
    expect(isResolvedFeatureAvailable({ affiliates: { available: true } }, "affiliates")).toBe(true);
    expect(isResolvedFeatureAvailable({ affiliates: { available: false } }, "affiliates")).toBe(false);
    expect(isResolvedFeatureAvailable({ affiliates: {} }, "affiliates")).toBe(false);
    expect(isResolvedFeatureAvailable({ affiliates: null }, "affiliates")).toBe(false);
    expect(isResolvedFeatureAvailable({}, "affiliates")).toBe(false);
  });

  test("missing resolved_features (self-hosted, org not loaded) counts as no", () => {
    expect(isResolvedFeatureAvailable(undefined, "affiliates")).toBe(false);
    expect(isResolvedFeatureAvailable(null, "affiliates")).toBe(false);
  });

  test("any one of several keys is enough", () => {
    expect(isResolvedFeatureAvailable({ course_analytics: { available: true } }, ADVANCED_ANALYTICS_KEYS)).toBe(true);
    expect(isResolvedFeatureAvailable({ analytics_advanced: { available: true } }, ADVANCED_ANALYTICS_KEYS)).toBe(true);
    expect(isResolvedFeatureAvailable({ analytics: { available: true } }, ADVANCED_ANALYTICS_KEYS)).toBe(false);
  });
});

describe("getResolvedFeatures", () => {
  test("reads org.config.config.resolved_features", () => {
    const rf = { seo: { available: true } };
    expect(getResolvedFeatures({ config: { config: { resolved_features: rf } } })).toBe(rf);
    expect(getResolvedFeatures(null)).toBeUndefined();
    expect(getResolvedFeatures({ config: {} })).toBeUndefined();
  });
});

describe("planOrGrantAllows", () => {
  test("a grant lets a lower plan in", () => {
    expect(planOrGrantAllows("standard", "pro", { analytics_advanced: granted() }, ADVANCED_ANALYTICS_KEYS)).toBe(true);
    expect(planOrGrantAllows("pro", "business", { scheduled_agents: granted({ required_plan: "business" }) }, "scheduled_agents")).toBe(true);
    expect(planOrGrantAllows("standard", "pro", { affiliates: granted() }, "affiliates")).toBe(true);
  });

  test("without a grant the plan rule is unchanged", () => {
    for (const plan of ["free", "personal", "personal-family", "standard"]) {
      expect(planOrGrantAllows(plan, "pro", {}, "affiliates")).toBe(false);
      expect(planOrGrantAllows(plan, "pro", undefined, "affiliates")).toBe(false);
    }
    for (const plan of ["pro", "business", "enterprise"]) {
      expect(planOrGrantAllows(plan, "pro", undefined, "affiliates")).toBe(true);
    }
  });

  test("never denies what the plan allows, even when the key reports false", () => {
    expect(planOrGrantAllows("pro", "pro", { affiliates: { available: false } }, "affiliates")).toBe(true);
  });

  test("self-hosted plans keep their behaviour (no keys sent)", () => {
    // EE resolves to 'enterprise', OSS to 'oss' (meets everything short of business).
    expect(planOrGrantAllows("enterprise", "business", undefined, "scheduled_agents")).toBe(true);
    expect(planOrGrantAllows("oss", "pro", undefined, ADVANCED_ANALYTICS_KEYS)).toBe(true);
    expect(planOrGrantAllows("oss", "business", undefined, "scheduled_agents")).toBe(false);
  });

  test("a grant on another feature does not leak", () => {
    expect(planOrGrantAllows("standard", "pro", { webhooks: granted() }, "affiliates")).toBe(false);
  });
});

describe("shouldShowPlanBadge", () => {
  test("without the feature signal the old rule holds", () => {
    expect(shouldShowPlanBadge({ currentPlan: "standard", requiredPlan: "pro" })).toBe(true);
    expect(shouldShowPlanBadge({ currentPlan: "pro", requiredPlan: "pro" })).toBe(false);
    expect(shouldShowPlanBadge({ currentPlan: "pro", requiredPlan: "pro", alwaysShow: true })).toBe(true);
    expect(shouldShowPlanBadge({ currentPlan: "standard", requiredPlan: "pro", featureAvailable: false })).toBe(true);
  });

  test("a feature the org has (plan or grant) never shows an upgrade badge", () => {
    expect(shouldShowPlanBadge({ currentPlan: "standard", requiredPlan: "pro", featureAvailable: true })).toBe(false);
    expect(
      shouldShowPlanBadge({ currentPlan: "standard", requiredPlan: "pro", featureAvailable: true, alwaysShow: true })
    ).toBe(false);
  });
});

describe("PlanBadge", () => {
  let org = null;
  mock.module("@components/Contexts/OrgContext", () => ({
    OrgContext: React.createContext(null),
    OrgProvider: ({ children }) => children,
    useOrg: () => org,
    useOrgMembership: () => ({ org, isUserPartOfTheOrg: true, orgslug: "acme" }),
  }));

  const render = async (props) => {
    const { default: PlanBadge } = await import("../components/Dashboard/Shared/PlanRestricted/PlanBadge.tsx");
    return renderToStaticMarkup(React.createElement(PlanBadge, props));
  };
  const withFeatures = (rf) => ({ config: { config: { resolved_features: rf } } });

  test("shows the upgrade badge below the plan when nothing is granted", async () => {
    org = withFeatures({ api_access: { available: false, required_plan: "pro" } });
    expect(await render({ currentPlan: "standard", requiredPlan: "pro", feature: "api_access" })).toContain("Pro");
  });

  test("hides it when the feature is granted", async () => {
    org = withFeatures({ api_access: granted() });
    expect(await render({ currentPlan: "standard", requiredPlan: "pro", feature: "api_access" })).toBe("");
  });

  test("ignores grants when no feature is passed (old behaviour)", async () => {
    org = withFeatures({ api_access: granted() });
    expect(await render({ currentPlan: "standard", requiredPlan: "pro" })).toContain("Pro");
  });

  test("self-hosted org without resolved keys keeps the plan rule", async () => {
    org = withFeatures(undefined);
    expect(await render({ currentPlan: "enterprise", requiredPlan: "pro", feature: "api_access" })).toBe("");
    expect(await render({ currentPlan: "oss", requiredPlan: "business", feature: "sso" })).toContain("Business");
  });

  test("no org loaded yet still renders by plan", async () => {
    org = null;
    expect(await render({ currentPlan: "standard", requiredPlan: "pro", feature: "api_access" })).toContain("Pro");
  });
});

// The dashboard sidebar lists an optional feature only when its state is "on".
describe("sidebar: granted optional features", () => {
  test("a granted feature reads as on", async () => {
    const { getOptionalFeatureState } = await import("../services/features/optionalFeatures.ts");
    const granted = { enabled: true, available: true, limit: 0, required_plan: "business", disabled_by: null, upgrade_plan: null, granted: true };
    expect(getOptionalFeatureState(granted).status).toBe("on");
  });
  test("granted but switched off by the org sits under turned off, not locked", async () => {
    const { getOptionalFeatureState } = await import("../services/features/optionalFeatures.ts");
    const off = { enabled: false, available: true, limit: 0, required_plan: "business", disabled_by: "org", upgrade_plan: null, granted: true };
    expect(getOptionalFeatureState(off)).toEqual({ status: "off", upgradePlan: null, disabledBy: "org" });
  });
  test("after the grant ends it is locked again", async () => {
    const { getOptionalFeatureState } = await import("../services/features/optionalFeatures.ts");
    const ended = { enabled: false, available: false, limit: 0, required_plan: "business", disabled_by: null, upgrade_plan: "business" };
    expect(getOptionalFeatureState(ended)).toEqual({ status: "locked", upgradePlan: "business", disabledBy: null });
  });
});
