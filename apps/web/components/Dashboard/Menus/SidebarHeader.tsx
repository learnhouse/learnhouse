'use client'
import React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import {
  ArrowSquareOut, CaretDown, Check, CurrencyCircleDollar, House, Plus, SidebarSimple,
} from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { usePlan } from '@components/Hooks/usePlan'
import { useOrgTrial } from '@components/Hooks/useOrgTrial'
import useAdminStatus, { seesPlatformHubFromSession } from '@components/Hooks/useAdminStatus'
import { isWhiteLabelPlan } from '@components/Hooks/useLearnHouseBranding'
import { planMeetsRequirement } from '@services/plans/plans'
import { planNameById } from '@/app/(hub)/_billing/planText'
import { getAbsoluteUriWithOrg, getDeploymentMode, getMainDomainUri, isMultiOrgModeEnabled } from '@services/config/config'
import OrgSquareLogo, { hasOrgLogo, OrgInitial } from '@components/Objects/Org/OrgSquareLogo'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@components/ui/dropdown-menu'
import CommandPaletteTrigger from '@components/Dashboard/CommandPalette/CommandPaletteTrigger'
import { FOCUS_RING, SidebarIconButton, SidebarLabel } from './sidebarKit'

function OrgTile({ org }: { org: any }) {
  return (
    <span className="block size-5 shrink-0 overflow-hidden rounded-[5px] bg-white">
      <OrgSquareLogo org={org} wideInsetClassName="p-px" fallback={<OrgInitial org={org} className="text-[10px]" />} />
    </span>
  )
}

const PLAN_DOT: Record<string, string> = {
  enterprise: 'bg-amber-300',
  business: 'bg-teal-300',
  pro: 'bg-purple-300',
  standard: 'bg-blue-300',
}

const ITEM = cn(
  'flex h-9 cursor-pointer items-center gap-2.5 rounded-lg px-2 text-[13px] text-white/70',
  'focus:bg-white/[0.08] focus:text-white [&>svg]:text-white/50',
)

function OrgLogo({ org, plan }: { org: any; plan: any }) {
  const whiteLabel = isWhiteLabelPlan(plan)
  if (!(planMeetsRequirement(plan, 'standard') && hasOrgLogo(org)) && !whiteLabel) {
    return <img src="/lrn-dash.svg" alt="" className="size-8 shrink-0" />
  }
  return (
    <span className="block size-8 shrink-0 overflow-hidden rounded-lg bg-white">
      <OrgSquareLogo
        org={org}
        wideInsetClassName="p-0.5"
        fallback={whiteLabel ? <OrgInitial org={org} /> : <img src="/lrn.svg" alt="" className="h-full w-full object-contain p-1" />}
      />
    </span>
  )
}

/** Where picking an organization leads: its dashboard, or its site for someone
 *  who only learns there. */
function orgHref(role: any): string {
  return getAbsoluteUriWithOrg(role.org.slug, role.role?.rights?.dashboard?.action_access ? '/dash' : '/')
}

export default function SidebarHeader({ collapsed, onCollapse, children }: {
  collapsed: boolean
  onCollapse: () => void
  children?: React.ReactNode
}) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const plan = usePlan()
  const mode = getDeploymentMode()
  const { canManageOrg } = useAdminStatus()
  // A running free trial takes the plan's place under the name (admins only).
  const trial = useOrgTrial(org?.id, canManageOrg)

  const planLabel =
    mode === 'ee' ? t('dashboard.nav.enterprise_edition') :
    mode === 'oss' ? 'OSS' :
    trial?.active ? t('dashboard.nav.trial_caption', { plan: planNameById(t, trial.plan, trial.plan), count: trial.days_left }) :
    planNameById(t, plan, plan)

  const planDot = mode === 'oss' ? 'bg-green-300' : PLAN_DOT[mode === 'ee' ? 'enterprise' : plan] ?? 'bg-white/30'

  // The hub routes (/home, /new, /billing) only exist with several organizations.
  const multiOrg = isMultiOrgModeEnabled()
  // With a single organization per install the others have no address to open.
  const others = !multiOrg ? [] : [
    ...new Map<number, any>(
      (session?.data?.roles || [])
        .filter((r: any) => r?.org?.id != null && r.org.id !== org?.id)
        .map((r: any) => [r.org.id, r]),
    ).values(),
  ]
  // Staff of a single school (an instructor, say) have no use for the platform
  // hub or for creating organizations; only people who run one do.
  const managesAnyOrg = seesPlatformHubFromSession(session)
  const showHub = multiOrg && managesAnyOrg

  return (
    <div className={cn('relative flex h-16 shrink-0 items-center gap-1', collapsed ? 'justify-center px-2' : 'pe-2.5 ps-3')}>
      <div className={collapsed ? '' : 'min-w-0 flex-1'}>
        <DropdownMenu>
          <DropdownMenuTrigger
            aria-label={`${org?.name ?? ''}, ${t('dashboard.nav.open_organizations_menu')}`}
            data-testid="sidebar-org-menu"
            className={cn('flex max-w-full min-w-0 items-center rounded-[10px] p-1.5 text-start transition-colors hover:bg-white/[0.05] data-[state=open]:bg-white/[0.08]', FOCUS_RING, !collapsed && 'gap-2.5')}
          >
            <OrgLogo org={org} plan={plan} />
            {!collapsed && (
              <>
                <span className="flex min-w-0 flex-col leading-tight">
                  <span dir="auto" className="truncate text-[14px] font-semibold text-white">{org?.name}</span>
                  <span className="mt-0.5 flex min-w-0 items-center gap-1.5 text-[11px] text-white/45">
                    <span aria-hidden="true" className={cn('size-1.5 shrink-0 rounded-full', planDot)} />
                    <span data-testid={trial?.active ? 'sidebar-trial' : undefined} className="truncate">{planLabel}</span>
                  </span>
                </span>
                <CaretDown aria-hidden="true" size={10} weight="bold" className="shrink-0 text-white/40" />
              </>
            )}
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="start"
            collisionPadding={12}
            className="w-64 rounded-xl border-white/10 bg-[#161617] p-1.5 text-white shadow-xl shadow-black/40"
          >
            <DropdownMenuLabel className="px-2 pb-1 pt-1.5 text-xs font-medium text-white/40">{t('common.organizations')}</DropdownMenuLabel>
            <div className="max-h-[40vh] overflow-y-auto scrollbar-hide">
              <DropdownMenuItem asChild className={cn(ITEM, 'text-white')}>
                <Link href="/dash" aria-current="true">
                  <OrgTile org={org} />
                  <SidebarLabel>{org?.name}</SidebarLabel>
                  <Check size={14} weight="bold" className="shrink-0" />
                </Link>
              </DropdownMenuItem>
              {others.map((r) => (
                <DropdownMenuItem key={r.org.id} asChild className={ITEM}>
                  <a href={orgHref(r)}>
                    <OrgTile org={r.org} />
                    <SidebarLabel>{r.org.name}</SidebarLabel>
                  </a>
                </DropdownMenuItem>
              ))}
            </div>
            {showHub && (
              <DropdownMenuItem asChild className={ITEM}>
                <a href={getMainDomainUri('/new')}>
                  <span className="flex size-5 shrink-0 items-center justify-center"><Plus size={14} weight="bold" /></span>
                  <span>{t('common.create_organization')}</span>
                </a>
              </DropdownMenuItem>
            )}
            <DropdownMenuSeparator className="-mx-1.5 my-1.5 bg-white/[0.08]" />
            <DropdownMenuItem asChild className={ITEM}>
              <Link href="/">
                <span className="flex size-5 shrink-0 items-center justify-center"><ArrowSquareOut size={16} weight="duotone" /></span>
                <span>{t('website.view_site')}</span>
              </Link>
            </DropdownMenuItem>
            {multiOrg && canManageOrg && (
              <DropdownMenuItem asChild className={ITEM}>
                <a href={getMainDomainUri(`/billing?org=${org?.slug ?? ''}`)}>
                  <span className="flex size-5 shrink-0 items-center justify-center"><CurrencyCircleDollar size={16} weight="duotone" /></span>
                  <span>{t('common.billing')}</span>
                </a>
              </DropdownMenuItem>
            )}
            {showHub && (
              <DropdownMenuItem asChild className={ITEM}>
                <a href={getMainDomainUri('/home')}>
                  <span className="flex size-5 shrink-0 items-center justify-center"><House size={16} weight="duotone" /></span>
                  <span>{t('common.home')}</span>
                </a>
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {!collapsed && (
        <>
          <CommandPaletteTrigger />
          <SidebarIconButton size="md" label={t('dashboard.nav.collapse_sidebar')} onClick={onCollapse}>
            <SidebarSimple size={17} weight="regular" data-dir-flip="" />
          </SidebarIconButton>
        </>
      )}
      {children}
    </div>
  )
}
