'use client'
import type React from 'react'
import { use, useState, ViewTransition } from 'react'
import { usePathname } from 'next/navigation'
import { pageHold } from '@/lib/dash/pageHold'

/**
 * A loading.tsx placeholder that shows only when the page is slow. It suspends
 * for a moment itself, and a placeholder that isn't ready makes React keep the
 * page people are on; the light on the page's edge says something is coming.
 * Then it fades out over the real page.
 */
export default function LoadingFade({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  // Kept in state: once on screen it must never wait again.
  const [hold] = useState(() => pageHold(pathname ?? ''))
  if (hold) use(hold)
  return (
    <ViewTransition default="none" exit="lh-page-change">
      <div className="contents" data-page-loading="">
        {children}
      </div>
    </ViewTransition>
  )
}
