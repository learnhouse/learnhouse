'use client'
import React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import {
  CaretRight, ChartBar, Code, FlowArrow, Gear, Key, LinkSimple, Lock, MagnifyingGlass, Palette, SlidersHorizontal, Wrench,
} from '@phosphor-icons/react'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { isSoloPlan } from '@/lib/dash/sidebarPages'
import { AIMark } from '@components/Objects/AI/AIBrand'
import { usePlan } from '@components/Hooks/usePlan'
import PlanBadge from '@components/Dashboard/Shared/PlanRestricted/PlanBadge'
import { FEATURES_SETTINGS_HREF } from '@services/features/optionalFeatures'
import { planMeetsRequirement, isFeatureAvailable } from '@services/plans/plans'
import { HoverMenu, HoverMenuContent, HoverMenuItem, HoverMenuLabel } from '@components/ui/hover-menu'
import { MENU_ITEM_CLASS, SidebarRow, type SidebarRowProps } from './sidebarKit'

interface SettingsLink {
  href: string
  label: string
  icon: PhosphorIcon | 'ai'
  plan?: 'standard' | 'pro' | 'business'
  feature?: string
}

/** A row's hint that a menu opens beside it. */
export const FlyoutCaret = () => (
  <CaretRight
    aria-hidden="true"
    size={11}
    weight="bold"
    className="me-1 text-white/30 opacity-0 transition-opacity group-hover/row:opacity-100 rtl:rotate-180"
  />
)

type MenuRowProps = Pick<SidebarRowProps, 'collapsed' | 'active' | 'actions'> & { navRef: React.RefObject<HTMLElement | null> }

/** Settings and the developer tools, side by side in one menu. */
export function SidebarSettings({ navRef, ...row }: MenuRowProps) {
  const { t } = useTranslation()
  const plan = usePlan()
  // Someone learning alone doesn't need to read about single sign-on: the
  // settings above their plan stay on the pages themselves.
  const onlyMine = isSoloPlan(plan)
  const tab = (key: string) => t(`dashboard.organization.settings.tabs.${key}`)
  const columns: { title: string; links: SettingsLink[] }[] = [
    {
      title: t('common.organization'),
      links: [
        { href: '/dash/org/settings/overview', label: tab('overview'), icon: ChartBar },
        { href: '/dash/org/settings/general', label: tab('general'), icon: Gear },
        { href: FEATURES_SETTINGS_HREF, label: tab('features'), icon: SlidersHorizontal },
        { href: '/dash/org/settings/branding', label: tab('branding'), icon: Palette },
        { href: '/dash/org/settings/ai', label: tab('ai'), icon: 'ai', plan: 'standard', feature: 'ai' },
        { href: '/dash/org/settings/other', label: tab('other'), icon: Wrench },
      ],
    },
    {
      title: t('dashboard.developers.breadcrumb'),
      links: [
        { href: '/dash/developers', label: t('dashboard.developers.nav.overview'), icon: Code },
        { href: '/dash/developers/api', label: tab('api'), icon: Key, plan: 'pro', feature: 'api_access' },
        { href: '/dash/developers/automations', label: tab('automations'), icon: FlowArrow, plan: 'pro', feature: 'webhooks' },
        { href: '/dash/developers/domains', label: tab('domains'), icon: LinkSimple, plan: 'pro', feature: 'custom_domains' },
        { href: '/dash/developers/seo', label: tab('seo'), icon: MagnifyingGlass },
        { href: '/dash/developers/sso', label: tab('sso'), icon: Lock, plan: 'business', feature: 'sso' },
      ],
    },
  ]
  return (
    <HoverMenu
      anchorRef={navRef}
      align="end"
      content={
        <HoverMenuContent className="flex w-[440px] rounded-xl">
          {columns.map((column) => (
            <div key={column.title} className="min-w-0 flex-1">
              <HoverMenuLabel className="px-3.5 text-white/40">{column.title}</HoverMenuLabel>
              {column.links.filter((l) => (!l.feature || isFeatureAvailable(l.feature)) && (!onlyMine || !l.plan || planMeetsRequirement(plan, l.plan))).map(({ href, label, icon: Icon, plan: requiredPlan, feature }) => (
                <HoverMenuItem key={href} asChild>
                  <Link href={href} className={MENU_ITEM_CLASS}>
                    {Icon === 'ai' ? <AIMark variant="app" size={16} alt="" /> : <Icon size={16} weight="duotone" className="shrink-0" />}
                    <span className="flex min-w-0 items-center">
                      <span className="truncate">{label}</span>
                      {requiredPlan && <PlanBadge currentPlan={plan} requiredPlan={requiredPlan} variant="dark" feature={feature} />}
                    </span>
                  </Link>
                </HoverMenuItem>
              ))}
            </div>
          ))}
        </HoverMenuContent>
      }
    >
      <SidebarRow {...row} href="/dash/org/settings/overview" icon={Gear} label={t('common.settings')} hasMenu trailing={<FlyoutCaret />} />
    </HoverMenu>
  )
}
