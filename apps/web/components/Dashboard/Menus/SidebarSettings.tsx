'use client'
import React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import {
  CaretRight, ChartBar, Code, DotsThree, FlowArrow, Gear, Key, LinkSimple, Lock, MagnifyingGlass, Palette, SlidersHorizontal, Wrench,
} from '@phosphor-icons/react'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { AIMark } from '@components/Objects/AI/AIBrand'
import { usePlan } from '@components/Hooks/usePlan'
import PlanBadge from '@components/Dashboard/Shared/PlanRestricted/PlanBadge'
import { FEATURES_SETTINGS_HREF, type OPTIONAL_FEATURES, type getOptionalFeatureState } from '@services/features/optionalFeatures'
import { HoverMenu, HoverMenuContent, HoverMenuItem, HoverMenuLabel, HoverMenuSeparator } from '@components/ui/hover-menu'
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
  const tab = (key: string) => t(`dashboard.organization.settings.tabs.${key}`)
  const columns: { title: string; links: SettingsLink[] }[] = [
    {
      title: t('common.organization'),
      links: [
        { href: '/dash/org/settings/overview', label: tab('overview'), icon: ChartBar },
        { href: '/dash/org/settings/general', label: tab('general'), icon: Gear },
        { href: FEATURES_SETTINGS_HREF, label: tab('features'), icon: SlidersHorizontal },
        { href: '/dash/org/settings/branding', label: tab('branding'), icon: Palette },
        { href: '/dash/org/settings/ai', label: tab('ai'), icon: 'ai', plan: 'standard' },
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
              {column.links.map(({ href, label, icon: Icon, plan: requiredPlan, feature }) => (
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

type FeatureState = { feature: (typeof OPTIONAL_FEATURES)[number] } & ReturnType<typeof getOptionalFeatureState>

/** Optional features that are not in the bar: turned off (a settings change
 *  away) or not in the plan (an upgrade away). */
export function SidebarMoreFeatures({ navRef, collapsed, features, canManage }: {
  navRef: React.RefObject<HTMLElement | null>
  collapsed: boolean
  features: FeatureState[]
  canManage: boolean
}) {
  const { t } = useTranslation()
  const plan = usePlan()
  const off = features.filter((f) => f.status === 'off')
  const locked = features.filter((f) => f.status === 'locked')
  if (off.length + locked.length === 0) return null
  const item = cn(MENU_ITEM_CLASS, 'text-white/45 hover:text-white/80')
  return (
    <HoverMenu
      anchorRef={navRef}
      align="end"
      content={
        <HoverMenuContent className="max-h-[85vh] w-64 overflow-y-auto rounded-xl">
          {off.length > 0 && <HoverMenuLabel className="px-3.5">{t('dashboard.nav.features_off')}</HoverMenuLabel>}
          {off.map(({ feature }) => (
            <HoverMenuItem key={feature.key} asChild>
              <Link href={feature.href} className={item}>
                <feature.Icon size={16} weight="duotone" />
                <span className="flex-1">{t(feature.labelKey)}</span>
                <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[10px] font-medium text-white/40">{t('dashboard.nav.feature_off_badge')}</span>
              </Link>
            </HoverMenuItem>
          ))}
          {off.length > 0 && locked.length > 0 && <HoverMenuSeparator />}
          {locked.length > 0 && <HoverMenuLabel className="px-3.5">{t('dashboard.nav.features_locked')}</HoverMenuLabel>}
          {locked.map(({ feature, upgradePlan }) => (
            <HoverMenuItem key={feature.key} asChild>
              <Link href={feature.href} className={item}>
                <feature.Icon size={16} weight="duotone" />
                <span className="flex-1">{t(feature.labelKey)}</span>
                {upgradePlan && <PlanBadge currentPlan={plan} requiredPlan={upgradePlan} variant="dark" alwaysShow noMargin />}
              </Link>
            </HoverMenuItem>
          ))}
          {canManage && (
            <>
              <HoverMenuSeparator />
              <HoverMenuItem asChild>
                <Link href={FEATURES_SETTINGS_HREF} className={MENU_ITEM_CLASS}>
                  <SlidersHorizontal size={16} weight="bold" />
                  <span>{t('dashboard.nav.manage_features')}</span>
                </Link>
              </HoverMenuItem>
            </>
          )}
        </HoverMenuContent>
      }
    >
      <SidebarRow icon={DotsThree} label={t('dashboard.nav.more_features')} collapsed={collapsed} hasMenu trailing={<FlyoutCaret />} />
    </HoverMenu>
  )
}
