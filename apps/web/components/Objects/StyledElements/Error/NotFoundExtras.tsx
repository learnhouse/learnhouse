'use client'
import { ArrowLeft, HomeIcon } from 'lucide-react'
import { usePathname } from 'next/navigation'
import React, { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ErrorShell, { ErrorActionRows, ErrorButton } from './ErrorShell'

/** The logo in the corner, linked to the home page. */
export function HomeLogo() {
  const { t } = useTranslation()
  return (
    <a href="/" aria-label={t('common.home')} className="opacity-80 transition-opacity hover:opacity-100">
      {/* Lazy: this page is part of every route's payload (the not-found
          boundary), and an eager <img> here made React preload the logo
          on every page, competing with the app's own scripts. */}
      <img src="/lrn-text.svg" alt="LearnHouse" width={120} height={18} loading="lazy" className="h-[18px] w-auto" />
    </a>
  )
}

/** The whole message of the 404 page. */
export function NotFoundCard() {
  const { t } = useTranslation()
  return (
    <ErrorShell
      flush
      kind="not_found"
      title={t('errors.not_found_page.title')}
      description={t('errors.not_found_page.description')}
      actions={
        <ErrorActionRows
          main={[
            <ErrorButton key="home" href="/" variant="primary" label={t('certificate.page.go_home')} icon={<HomeIcon size={15} />} />,
            <GoBackButton key="back" />,
          ]}
        />
      }
    >
      <RequestedPath />
    </ErrorShell>
  )
}

/** The address that missed, so a typo is easy to spot. */
export function RequestedPath() {
  const pathname = usePathname()
  if (!pathname || pathname === '/') return null
  return (
    <code
      dir="ltr"
      className="max-w-full truncate rounded-lg bg-gray-50 px-2.5 py-1 font-mono text-xs text-gray-500 ring-1 ring-gray-100"
    >
      {pathname}
    </code>
  )
}

/** "Go back" only when there's somewhere to go back to. */
export function GoBackButton() {
  const { t } = useTranslation()
  const [canGoBack, setCanGoBack] = useState(false)
  useEffect(() => setCanGoBack(window.history.length > 1), [])
  if (!canGoBack) return null
  return (
    <ErrorButton
      onClick={() => window.history.back()}
      label={t('errors.actions.go_back')}
      icon={<ArrowLeft size={15} className="rtl:rotate-180" />}
    />
  )
}
