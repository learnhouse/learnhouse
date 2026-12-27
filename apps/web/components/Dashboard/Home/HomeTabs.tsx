'use client'
import React from 'react'
import { usePathname } from 'next/navigation'
import { useTranslation } from 'react-i18next'
import { Globe, House } from '@phosphor-icons/react'
import { useIsOrgStaff } from '@components/Hooks/useIsOrgStaff'
import { DashTabBar } from '@components/Dashboard/Shared/DashTabBar/DashTabBar'

/** Home has two sides: the school at a glance, and its public website. The
 *  website is for admins; without it there is nothing to switch to. */
export default function HomeTabs() {
  const { t } = useTranslation()
  const pathname = usePathname() || ''
  if (!useIsOrgStaff()) return null
  const onWebsite = pathname.startsWith('/dash/website')
  return (
    <DashTabBar
      className="-mt-2 border-b border-neutral-200 [&_[role=tab]]:-mb-px"
      tabs={[
        { key: 'overview', label: t('dashboard.organization.settings.tabs.overview'), icon: <House />, href: '/dash', active: !onWebsite },
        { key: 'website', label: t('website.title'), icon: <Globe />, href: '/dash/website', active: onWebsite },
      ]}
    />
  )
}
