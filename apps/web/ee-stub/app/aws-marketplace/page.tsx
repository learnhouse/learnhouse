import { notFound } from 'next/navigation'

// AWS Marketplace is an Enterprise integration; without EE its setup page does not exist.
export default function AwsMarketplacePage() {
  notFound()
}
