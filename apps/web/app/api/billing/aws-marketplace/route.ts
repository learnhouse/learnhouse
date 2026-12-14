// AWS Marketplace fulfillment URL. Resolves to the EE implementation when present, to a 404 stub otherwise.
export const dynamic = "force-dynamic";
export { GET, POST } from "@ee/app/api/billing/aws-marketplace/route";
