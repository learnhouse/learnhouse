'use client'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { WarningCircle } from '@phosphor-icons/react'
import { Button, EmptyState } from '@components/Dashboard/Shared/DashKit/DashKit'
import { classifyError } from '@lib/errors/classify'

// The kinds that explain a failed load. The rest of the catalog talks about
// something the reader did (a form, a payment, an upload).
const EXPLAINED = new Set([
  'auth_session',
  'plan_limit',
  'permission',
  'rate_limit',
  'not_found',
  'offline',
  'service_unavailable',
  'timeout',
  'server',
])

/**
 * Shown in place of a list or a page part whose request failed, so a failure
 * never reads as "nothing here". Put it inside a `Panel`. With React Query,
 * render it on `isLoadingError`: that is only true while there is no data, so a
 * failed background refresh keeps what is already on screen.
 */
export default function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useTranslation()
  const { category } = classifyError(error)
  const explained = EXPLAINED.has(category.kind)
  // Asking again can't change what the reader is allowed to see.
  const final = category.kind === 'permission' || category.kind === 'plan_limit'
  return (
    <div role="alert">
      <EmptyState
        icon={<WarningCircle size={22} />}
        title={explained ? category.title : t('errors.default_title')}
        description={explained ? category.description : t('errors.default_description')}
        action={final ? undefined : <Button onClick={onRetry}>{t('activity_session.locked.retry')}</Button>}
      />
    </div>
  )
}
