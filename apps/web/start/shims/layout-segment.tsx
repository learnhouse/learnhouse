// Next's useSelectedLayoutSegment(s) answer "which child is active below the
// layout I am in". A Start layout route wraps its Next layout component in
// <LayoutSegmentScope> with its own matched pathname; the hooks read it and
// return the segments of the current path below it.

import { createContext, useContext, type ReactNode } from 'react'
import { useLocation } from '@tanstack/react-router'

const LayoutBase = createContext<string | null>(null)

export function LayoutSegmentScope({ base, children }: { base: string; children: ReactNode }) {
  return <LayoutBase.Provider value={base.replace(/\/$/, '')}>{children}</LayoutBase.Provider>
}

export function useLayoutSegments(): string[] {
  const base = useContext(LayoutBase)
  const pathname = useLocation({ select: (l) => l.pathname })
  if (base === null || !pathname.startsWith(base)) return []
  return pathname
    .slice(base.length)
    .split('/')
    .filter(Boolean)
    .map((s) => decodeURIComponent(s))
}

export function useLayoutSegment(): string | null {
  return useLayoutSegments()[0] ?? null
}
