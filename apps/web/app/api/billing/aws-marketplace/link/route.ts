// Attach an AWS Marketplace subscription to an org. Resolves to the EE implementation when present, to a 404 stub otherwise.
export const dynamic = "force-dynamic";
export { POST } from "@ee/app/api/billing/aws-marketplace/link/route";
