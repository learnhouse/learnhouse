'use client'

import React, { Suspense, use } from 'react'
import PageLoading from '@components/Objects/Loaders/PageLoading'
import { loadAdminStrings } from '@/lib/i18n'

function WaitForAdminStrings({ children }: { children: React.ReactNode }) {
  use(loadAdminStrings())
  return <>{children}</>
}

/**
 * Holds the dashboard, editor and backoffice until their English strings are
 * in (lib/i18n.ts splits them out of the public bundle).
 *
 * On the server the strings are always there, so nothing waits. During
 * hydration a suspended boundary keeps the server HTML on screen and hydrates
 * once the file lands, so there is no mismatch and no flash. Only a client-side
 * navigation into one of these areas can show the loader, and only for the time
 * the file takes to fetch.
 *
 * Every route under scripts/split-en-locale.js ADMIN_ROUTE_DIRS must render
 * inside this component.
 */
export default function AdminStrings({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<PageLoading />}>
      <WaitForAdminStrings>{children}</WaitForAdminStrings>
    </Suspense>
  )
}
