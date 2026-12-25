'use client'
import { useTranslation } from 'react-i18next'
import {
  Buildings, ChalkboardSimple, ChartBar, Circuitry, CurrencyCircleDollar, Files, FolderSimple, Garage, Headphones, Lightning, Newspaper,
  Plug, SealCheck, TreeStructure, Users, VideoCamera,
} from '@phosphor-icons/react'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { useOrg } from '@components/Contexts/OrgContext'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { useIsOrgStaff } from '@components/Hooks/useIsOrgStaff'
import { getDeploymentMode } from '@services/config/config'
import { isOrgAnalyticsAvailable } from '@ee/components/Analytics/availability'
import { useTrainingPages } from '@ee/components/HR/Training/trainingPages'
import { SIDEBAR_SECTIONS, type SidebarPageKey, type SidebarSectionKey } from '@/lib/dash/sidebarPages'

/** A dashboard page a menu can list. `path` covers the pages below it. */
export interface DashPage {
  key: SidebarPageKey
  section: SidebarSectionKey
  href: string
  path: string
  label: string
  icon: PhosphorIcon
}

type PageDef = Omit<DashPage, 'key' | 'section'> & { available: boolean }

/** The pages this member can open in this organization, in sidebar order.
 *  Home, Atlas, Courses and Settings have rows of their own. */
export function useDashPages(): DashPage[] {
  const { t } = useTranslation()
  const org = useOrg() as any
  const { rights } = useAdminStatus()
  const isOrgStaff = useIsOrgStaff()
  const training = useTrainingPages()

  const features = org?.config?.config?.resolved_features
  const isOn = (key: string) => features?.[key]?.enabled === true
  const page = (path: string, label: string, icon: PhosphorIcon, available: boolean, href = path): PageDef => ({ path, label, icon, available, href })

  const defs: Record<SidebarPageKey, PageDef> = {
    paths: page('/dash/paths', t('paths.title'), Circuitry, isOn('paths')),
    library: page('/dash/library', t('library.library'), FolderSimple, isOn('folders')),
    assignments: page('/dash/assignments', t('common.assignments'), Files, true),
    playgrounds: page('/dash/playgrounds', t('common.playgrounds'), Lightning, isOn('playgrounds')),
    boards: page('/dash/boards', t('boards.boards'), ChalkboardSimple, isOn('boards')),
    podcasts: page('/dash/podcasts', t('podcasts.podcasts'), Headphones, isOn('podcasts')),
    live_sessions: page('/dash/live-sessions', t('live_sessions.title'), VideoCamera, isOn('live_sessions')),
    users: page('/dash/users', t('dashboard.home.members'), Users, isOrgStaff || rights?.users?.action_read === true, '/dash/users/settings/users'),
    communities: page('/dash/communities', t('communities.title'), Garage, isOn('communities')),
    training: page('/dash/training', t('hr.training.nav'), SealCheck, training.training, '/dash/training/compliance'),
    my_team: page('/dash/my-team', t('hr.team.title'), TreeStructure, training.myTeam),
    // Organizations the academy trains, with their own spaces.
    companies: page('/dash/companies', t('companies.title'), Buildings, isOrgStaff && getDeploymentMode() !== 'oss' && isOn('company_seats')),
    newsletter: page('/dash/newsletter', t('newsletter.common.title'), Newspaper, isOrgStaff && isOn('newsletter'), '/dash/newsletter/overview'),
    analytics: page('/dash/analytics', t('common.analytics'), ChartBar, isOrgStaff && isOrgAnalyticsAvailable()),
    payments: page('/dash/payments', t('common.payments'), CurrencyCircleDollar, isOrgStaff && isOn('payments'), '/dash/payments/overview'),
    integrations: page('/dash/integrations', t('dashboard.integrations.title'), Plug, isOrgStaff),
  }

  return (Object.keys(SIDEBAR_SECTIONS) as SidebarSectionKey[]).flatMap((section) =>
    SIDEBAR_SECTIONS[section].flatMap((key: SidebarPageKey): DashPage[] => {
      const { available, ...def } = defs[key]
      return available ? [{ key, section, ...def }] : []
    }),
  )
}
