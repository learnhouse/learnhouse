// The AWS Marketplace registration this browser arrived with. Resolves to the EE implementation when present, to a 404 stub otherwise.
export const dynamic = "force-dynamic";
export { GET } from "@ee/app/api/billing/aws-marketplace/registration/route";
