import type { Metadata } from 'next'
import { notFound } from 'next/navigation'

// OSS stub: library folders require Enterprise Edition.
export async function generateMetadata(): Promise<Metadata> {
  return { robots: { index: false, follow: false } }
}

export default function Page() {
  notFound()
}
