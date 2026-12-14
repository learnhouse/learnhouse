import type { Metadata } from 'next'
import type { ReactNode } from 'react'
import MainContent from '@components/Objects/Accessibility/MainContent'

// Member-only / launch pages: never search content.
export const metadata: Metadata = { robots: { index: false, follow: false } }

export default function NoindexLayout({ children }: { children: ReactNode }) {
  return <MainContent>{children}</MainContent>
}
