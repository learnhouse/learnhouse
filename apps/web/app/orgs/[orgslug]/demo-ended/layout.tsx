import type { ReactNode } from 'react'
import MainContent from '@components/Objects/Accessibility/MainContent'

// The page's main landmark and skip-link target (the root layout has none).
export default function Layout({ children }: { children: ReactNode }) {
  return <MainContent>{children}</MainContent>
}
