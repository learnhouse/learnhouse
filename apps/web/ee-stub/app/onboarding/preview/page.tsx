import type { Metadata } from 'next'
import { notFound } from 'next/navigation'

export const metadata: Metadata = {
  robots: { index: false, follow: false },
}

// The Atlas onboarding preview is an Enterprise feature; without EE it does not exist.
export default function OnboardingPreviewPage() {
  notFound()
}
