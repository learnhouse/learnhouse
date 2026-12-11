// AWS Marketplace is an Enterprise integration. Without EE no organization is
// billed through AWS, and there is nothing to refresh.

export const AWS_REGISTRATION_COOKIE = "LH_aws_marketplace";
export const AWS_REGISTRATION_MAX_AGE = 24 * 60 * 60;

export interface AwsRegistration {
  status: "pending" | "active" | "ended";
  org_id: number | null;
  plan: string | null;
  dimension: string | null;
  expires_at: string | null;
  account_hint: string;
}

export interface AwsOrgBilling {
  managed: boolean;
  plan?: string | null;
  expires_at?: string | null;
}

export class AwsMarketplaceApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "AwsMarketplaceApiError";
    this.status = status;
  }
}

const unavailable = async (): Promise<never> => {
  throw new AwsMarketplaceApiError(404, "AWS Marketplace is not available");
};

export const resolveRegistration = (_registrationToken: string) => unavailable();
export const getRegistration = (_registrationId: string) => unavailable();
export const linkRegistration = (_registrationId: string, _orgId: number, _userId?: number) => unavailable();
export const forwardEvent = (_event: unknown) => unavailable();
export const getOrgAwsBilling = async (_orgId: string | number): Promise<AwsOrgBilling> => ({ managed: false });

export async function refreshAll(): Promise<null> {
  return null;
}

export async function isAwsBilled(_orgId: string | number): Promise<boolean> {
  return false;
}

export function secretMatches(_provided: string | null, _expected: string | undefined): boolean {
  return false;
}
