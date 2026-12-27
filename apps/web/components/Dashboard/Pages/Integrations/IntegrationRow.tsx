'use client'
import React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import { Skeleton, StatusDot, buttonClass, type Status } from '@/design'
import { useOrg } from '@components/Contexts/OrgContext'
import { usePlan } from '@components/Hooks/usePlan'
import PlanBadge from '@components/Dashboard/Shared/PlanRestricted/PlanBadge'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { useLHAnalytics, AnalyticsEvent } from '@services/analytics'
import { getUpgradeUrl, getUriWithOrg } from '@services/config/config'
import { CONTACT_SALES_URL } from '@services/plans/contact'
import type { IntegrationEntry } from './catalog'
import { BrandLogo, BrandStrip, LogoTile } from './brandLogos'
import type { IntegrationState, IntegrationStatus } from './types'

const DOT: Partial<Record<IntegrationStatus, Status>> = { on: 'success', attention: 'warning' }

/** One integration: its logo, what it does, where it stands and one way in. */
export default function IntegrationRow({ entry, state }: { entry: IntegrationEntry; state: IntegrationState }) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const { logo: Logo } = entry
  const name = t(`dashboard.integrations.items.${entry.key}.name`)

  return (
    <li id={`integration-${entry.key}`} className="flex @max-xl:flex-wrap items-center gap-x-3.5 gap-y-3 px-5 py-4">
      <LogoTile>{typeof Logo === 'string' ? <BrandLogo brand={Logo} size={20} /> : <Logo size={20} weight="fill" className="text-neutral-500" />}</LogoTile>
      <div className="flex-1 min-w-0 @max-xl:basis-52">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          <h3 className="text-sm font-semibold text-neutral-900">{name}</h3>
          {entry.worksWith && <BrandStrip brands={entry.worksWith} />}
        </div>
        <p className="mt-0.5 text-[13px] leading-relaxed text-neutral-500">{t(`dashboard.integrations.items.${entry.key}.description`)}</p>
      </div>
      <div className="flex items-center gap-3 @xl:shrink-0 @max-xl:w-full @max-xl:ps-[54px] @max-xl:flex-row-reverse @max-xl:justify-end">
        <State state={state} />
        <Action entry={entry} state={state} name={name} orgslug={org?.slug ?? ''} />
      </div>
    </li>
  )
}

function State({ state }: { state: IntegrationState }) {
  const { t } = useTranslation()
  const plan = usePlan()
  if (state.status === 'loading') return <Skeleton className="h-4 w-20" />
  if (state.status === 'locked') return <PlanBadge currentPlan={plan} requiredPlan={state.requiredPlan ?? 'pro'} noMargin alwaysShow />

  // "Set up" beside it already says so: only screen readers need the words.
  if (state.status === 'off') return <span className="sr-only">{t('dashboard.integrations.states.off')}</span>

  const dot = DOT[state.status]
  const label =
    state.status === 'on' && state.count
      ? t('dashboard.integrations.states.active', { count: state.count })
      : t(`dashboard.integrations.states.${state.status}`)
  // The green dot says it is connected; the account says to what.
  const account = state.status === 'on' ? state.account : undefined
  return (
    <span title={account} className={`inline-flex items-center gap-1.5 text-xs min-w-0 ${dot ? 'font-medium text-neutral-700' : 'text-neutral-400'}`}>
      {dot && <StatusDot status={dot} />}
      <span className="truncate max-w-48">{account ? <bdi>{account}</bdi> : label}</span>
      {account && <span className="sr-only">{label}</span>}
    </span>
  )
}

function Action({
  entry,
  state,
  name,
  orgslug,
}: {
  entry: IntegrationEntry
  state: IntegrationState
  name: string
  orgslug: string
}) {
  const { t } = useTranslation()
  const { canManageOrg } = useAdminStatus()
  const { track } = useLHAnalytics('dashboard')

  if (state.status === 'loading' || state.status === 'admin_only') return null
  if (state.status === 'locked') {
    // Enterprise is sold through a conversation, every other plan on the billing page.
    const contactSales = state.requiredPlan === 'enterprise'
    const href = contactSales ? CONTACT_SALES_URL : getUpgradeUrl(orgslug)
    // Only the people who run the organization can change its plan.
    if (!canManageOrg || !href) return null
    const label = t(contactSales ? 'common.plans.gate.talk_to_us' : 'dashboard.integrations.actions.see_plans')
    return (
      <a
        href={href}
        target={contactSales ? '_blank' : undefined}
        rel={contactSales ? 'noopener noreferrer' : undefined}
        onClick={() =>
          track(AnalyticsEvent.FeatureGateUpgradeClicked, {
            feature: entry.key,
            upsell_plan: state.requiredPlan,
            mode: contactSales ? 'contact' : 'compare',
          })
        }
        className={buttonClass('secondary', 'sm')}
        aria-label={`${label}: ${name}`}
      >
        {label}
      </a>
    )
  }

  const label =
    state.status === 'off'
      ? t('dashboard.integrations.actions.set_up')
      : state.status === 'ready' && entry.action
        ? t(`dashboard.integrations.actions.${entry.action}`)
        : t(state.status === 'disabled' || state.status === 'error' ? 'dashboard.integrations.actions.open' : 'dashboard.integrations.actions.manage')
  return (
    <Link href={getUriWithOrg(orgslug, entry.href)} className={buttonClass('secondary', 'sm')} aria-label={`${label}: ${name}`}>
      {label}
    </Link>
  )
}
