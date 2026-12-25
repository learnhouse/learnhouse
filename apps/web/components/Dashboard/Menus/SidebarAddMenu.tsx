'use client'
import React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import { Plus, SlidersHorizontal } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { usePlan } from '@components/Hooks/usePlan'
import PlanBadge from '@components/Dashboard/Shared/PlanRestricted/PlanBadge'
import { FEATURES_SETTINGS_HREF, type OPTIONAL_FEATURES, type getOptionalFeatureState } from '@services/features/optionalFeatures'
import { HoverMenu, HoverMenuContent, HoverMenuItem, HoverMenuLabel, HoverMenuSeparator } from '@components/ui/hover-menu'
import { FOCUS_RING, MENU_ITEM_CLASS } from './sidebarKit'

export type FeatureState = { feature: (typeof OPTIONAL_FEATURES)[number] } & ReturnType<typeof getOptionalFeatureState>

/** The plus beside a section's title: features that belong there but are
 *  turned off (a settings change away) or above the plan (an upgrade away).
 *  Clicking it opens the switches. */
export default function SidebarAddMenu({ navRef, section, features }: {
  navRef: React.RefObject<HTMLElement | null>
  /** The section's name. */
  section: string
  features: FeatureState[]
}) {
  const { t } = useTranslation()
  const plan = usePlan()
  const label = t('dashboard.nav.add_to_section', { name: section })
  if (features.length === 0) return null
  return (
    <HoverMenu
      anchorRef={navRef}
      content={
        <HoverMenuContent className="w-60 rounded-xl">
          <HoverMenuLabel className="px-3.5 text-white/40">{label}</HoverMenuLabel>
          {features.map(({ feature, status, upgradePlan }) => (
            <HoverMenuItem key={feature.key} asChild>
              <Link href={feature.href} className={MENU_ITEM_CLASS}>
                <feature.Icon size={16} weight="fill" className="shrink-0 text-white/50" />
                <span className="min-w-0 flex-1 truncate">{t(feature.labelKey)}</span>
                {status === 'locked'
                  ? upgradePlan && <PlanBadge currentPlan={plan} requiredPlan={upgradePlan} variant="dark" alwaysShow noMargin />
                  : <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[10px] font-medium text-white/40">{t('dashboard.nav.feature_off_badge')}</span>}
              </Link>
            </HoverMenuItem>
          ))}
          <HoverMenuSeparator />
          <HoverMenuItem asChild>
            <Link href={FEATURES_SETTINGS_HREF} className={MENU_ITEM_CLASS}>
              <SlidersHorizontal size={16} weight="bold" className="shrink-0 text-white/50" />
              <span>{t('dashboard.nav.manage_features')}</span>
            </Link>
          </HoverMenuItem>
        </HoverMenuContent>
      }
    >
      <Link
        href={FEATURES_SETTINGS_HREF}
        prefetch={false}
        aria-label={label}
        className={cn('flex size-6 items-center justify-center rounded-md text-white/40 transition-colors hover:bg-white/[0.08] hover:text-white', FOCUS_RING)}
      >
        <Plus size={12} weight="bold" />
      </Link>
    </HoverMenu>
  )
}
