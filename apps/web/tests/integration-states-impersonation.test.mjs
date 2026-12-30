// The API refuses webhooks and API tokens to someone impersonating a member.
// The Integrations page must not ask for them then: every refusal was an error.

import { beforeEach, expect, mock, test } from "bun:test";

let impersonation = null;
let asked = [];

mock.module("@tanstack/react-query", () => ({
  useQuery: ({ queryKey, enabled }) => {
    if (enabled) asked.push(queryKey.join("/"));
    return { data: undefined, isLoading: false, isError: false };
  },
}));
mock.module("@components/Contexts/OrgContext", () => ({ useOrg: () => ({ id: 7 }) }));
mock.module("@components/Contexts/LHSessionContext", () => ({
  useLHSession: () => ({ data: { tokens: { access_token: "t" }, impersonation } }),
}));
mock.module("@components/Hooks/useAdminStatus", () => ({ default: () => ({ canManageOrg: true }) }));
mock.module("@components/Hooks/useIsOrgStaff", () => ({ useIsOrgStaff: () => true }));
mock.module("@components/Hooks/useResolvedFeature", () => ({ useResolvedFeature: () => ({ loading: false, requiredPlan: null }) }));
mock.module("@ee/components/Integrations/integrationStates", () => ({ useEnterpriseIntegrationStates: () => ({}) }));
mock.module("@/lib/query/keys", () => ({ queryKeys: { org: { automations: (id) => ["org", id, "webhooks"] } } }));
mock.module("@services/api_tokens/api_tokens", () => ({ listAPITokens: () => [] }));
mock.module("@services/auth/sso", () => ({ getSSOConfig: () => null }));
mock.module("@services/config/config", () => ({ getAPIUrl: () => "http://api.test/" }));
mock.module("@services/utils/ts/requests", () => ({ apiFetch: () => [] }));
mock.module("@services/plans/plans", () => ({ isFeatureAvailable: () => true }));

const { useIntegrationStates } = await import("../components/Dashboard/Pages/Integrations/useIntegrationStates.ts");

beforeEach(() => {
  impersonation = null;
  asked = [];
});

test("staff see the state of webhooks and API tokens", () => {
  const states = useIntegrationStates();
  expect(asked).toContain("org/7/webhooks");
  expect(asked).toContain("org/7/api-tokens");
  expect(states.webhooks).toEqual({ status: "off" });
  expect(states.api).toEqual({ status: "off" });
});

test("while impersonating, neither is asked for", () => {
  impersonation = { actor: "someone" };
  const states = useIntegrationStates();
  expect(asked).not.toContain("org/7/webhooks");
  expect(asked).not.toContain("org/7/api-tokens");
  expect(states.webhooks).toEqual({ status: "admin_only" });
  expect(states.api).toEqual({ status: "admin_only" });
});
