import type { Metadata } from 'next'
import { notFound } from 'next/navigation'

// OSS stub: connecting AI apps requires Enterprise Edition.
export const metadata: Metadata = { robots: { index: false, follow: false } }

export default function Page() {
  notFound()
}
