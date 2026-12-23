'use client'
import React, { useEffect, useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { motion } from 'motion/react'
import {
  BookOpen, Briefcase, Buildings, ChalkboardSimple, ChartBar, ChatCircleText, Circuitry, CurrencyCircleDollar, Files, FolderSimple,
  Garage, Gear, Headphones, House, Lightning, Megaphone, Newspaper, SealCheck, Star, TreeStructure, Users, VideoCamera,
} from '@phosphor-icons/react'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { queryKeys } from '@/lib/query/keys'
import { keepOrder, recentWithFallback, useVisitedCourses, type RecentCourse } from '@/lib/dash/recentCourses'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { usePlan } from '@components/Hooks/usePlan'
import { useOnboarding } from '@components/Hooks/useOnboarding'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { useIsOrgStaff } from '@components/Hooks/useIsOrgStaff'
import AdminAuthorization from '@components/Security/AdminAuthorization'
import CommandPaletteTrigger from '@components/Dashboard/CommandPalette/CommandPaletteTrigger'
import OnboardingSidebarBox from '@components/Dashboard/Onboarding/OnboardingSidebarBox'
import { useDashNavPrefetch } from '@components/Dashboard/Shared/useDashNavPrefetch'
import { HoverMenu } from '@components/ui/hover-menu'
import { TooltipProvider } from '@components/ui/tooltip'
import { getAPIUrl, getDeploymentMode, isMultiOrgModeEnabled } from '@services/config/config'
import { apiFetch } from '@services/utils/ts/requests'
import { getCourseThumbnailMediaDirectory } from '@services/media/media'
import { OPTIONAL_FEATURES, getOptionalFeatureState, type OptionalFeatureKey } from '@services/features/optionalFeatures'
import { AnalyticsEvent, useLHAnalytics } from '@services/analytics'
import { useAtlasMini } from '@ee/components/Atlas/AtlasMiniContext'
import AtlasNavItem from '@ee/components/Atlas/AtlasNavItem'
import { useAtlasSidebarChats } from '@ee/components/Atlas/sidebarChats'
import TrainingNavItems from '@ee/components/HR/Training/TrainingNavItems'
import { isOrgAnalyticsAvailable } from '@ee/components/Analytics/availability'
import SidebarFooter from './SidebarFooter'
import SidebarGroup, { SidebarFlyout, SidebarFlyoutLink, type SidebarEntry } from './SidebarGroup'
import SidebarHeader from './SidebarHeader'
import SidebarResizeHandle from './SidebarResizeHandle'
import { SidebarMoreFeatures, SidebarSettings } from './SidebarSettings'
import SidebarUpgradeBox from './SidebarUpgradeBox'
import {
  CourseThumb, SidebarRow, SidebarSection, SidebarSubList, SidebarSubRow, SidebarSubSkeleton, StarButton, useSidebarOpen,
} from './sidebarKit'
import { SIDEBAR_COLLAPSED_WIDTH, setSidebarPrefs, useSidebarPrefs } from './sidebarWidth'
import { useFavorites } from './useFavorites'

const RECENT_COURSES = 3

/** A dashboard page that can be starred. `path` covers the pages below it. */
interface NavPage {
  key: string
  href: string
  path: string
  label: string
  icon: PhosphorIcon
  show: boolean
}

interface FavoriteRow {
  key: string
  href: string
  label: string
  icon?: PhosphorIcon
  leading?: React.ReactNode
  active: boolean
  onStar: () => void
  onClick?: (_e: React.MouseEvent<HTMLElement>) => void
}

const courseId = (uuid: string) => uuid.replace('course_', '')
const courseHref = (uuid: string) => `/dash/courses/course/${courseId(uuid)}/general`

/** A fine dot grid and a soft glow, fading in from one end of the bar and out
 *  before its sides, so the edge stays one flat color. Decorative; it sits
 *  under the rows (isolate + -z-10). */
function Backdrop({ at }: { at: 'top' | 'bottom' }) {
  const mask = `radial-gradient(66% 100% at 50% ${at === 'top' ? '0%' : '100%'}, black 0%, transparent 72%)`
  return (
    <div aria-hidden="true" className={cn('pointer-events-none absolute inset-x-0 -z-10 overflow-hidden', at === 'top' ? 'top-0 h-44' : 'bottom-0 h-56')}>
      <div
        className="absolute inset-0"
        style={{
          backgroundImage: 'radial-gradient(rgba(255,255,255,0.16) 1px, transparent 1.2px)',
          backgroundSize: '14px 14px',
          backgroundPosition: `center ${at}`,
          maskImage: mask,
          WebkitMaskImage: mask,
        }}
      />
      <div
        className="absolute inset-0"
        style={{
          background: `radial-gradient(62% 75% at 50% ${at === 'top' ? '-15%' : '115%'}, rgba(255,255,255,0.09) 0%, rgba(255,255,255,0.03) 45%, transparent 75%)`,
        }}
      />
    </div>
  )
}

/** The page lies on the bar like a sheet: one frame draws the edge between
 *  them, down the side and around the top corner. Its outer shadow paints the
 *  corner in the bar's color, and it starts a pixel inside the bar so no gap
 *  shows at odd zoom levels. Browsers with corner-shape get a continuous
 *  curve, which needs a larger radius to look the same size. */
function PageFrame() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 -end-16 w-[65px] overflow-hidden [mask-image:linear-gradient(to_right,black_18px,transparent_42px)] rtl:[mask-image:linear-gradient(to_left,black_18px,transparent_42px)]">
      <div className="absolute -bottom-px -end-8 start-px top-0 rounded-ss-[14px] border-s border-t border-[var(--lh-edge)] shadow-[0_0_0_24px_var(--lh-bar)] [corner-shape:superellipse(1.5)] supports-[corner-shape:squircle]:rounded-ss-[20px]" />
    </div>
  )
}

function DashLeftMenu() {
  const org = useOrg() as any
  const session = useLHSession() as any
  const { t, i18n } = useTranslation()
  const { track } = useLHAnalytics('dashboard')
  const pathname = usePathname() || ''
  const navRef = useRef<HTMLElement>(null)

  // Width and collapsed state live in a small per-browser store; the server
  // renders the defaults and the stored values apply on the client.
  const sidebarPrefs = useSidebarPrefs()
  const isCollapsed = sidebarPrefs.collapsed
  const [resizing, setResizing] = useState(false)
  // No width animation for the first frame, so a stored width doesn't slide
  // in from the default on load.
  const [animateWidth, setAnimateWidth] = useState(false)
  useEffect(() => {
    const id = requestAnimationFrame(() => setAnimateWidth(true))
    return () => cancelAnimationFrame(id)
  }, [])
  const expand = () => setSidebarPrefs({ collapsed: false })

  // The setup checklist leads the bar until it is complete or dismissed.
  const onboarding = useOnboarding()
  const showOnboarding = !isCollapsed && onboarding.welcomeSeen && !onboarding.dismissed && !onboarding.allCompleted
  // Until the first course exists, settings stay in the background so a new
  // school's first stop is a course, not configuration.
  const noCourseYet = onboarding.loaded && onboarding.steps.some((s) => s.id === 'create_course' && !s.completed)
  // The checklist is still running for this org (known, not put away, not done).
  const setupOpen = onboarding.loaded && !onboarding.dismissed && !onboarding.allCompleted

  // Hover/focus on any link below warms its page and data before the click.
  const navPrefetch = useDashNavPrefetch()
  const plan = usePlan()
  const { canManageOrg, rights } = useAdminStatus()
  const isOrgStaff = useIsOrgStaff()
  const canSeeUsers = isOrgStaff || rights?.users?.action_read === true

  // ── Courses: the ones opened last, then the newest to fill the list ──────
  const token = session?.data?.tokens?.access_token
  const latestCourses = useQuery<RecentCourse[]>({
    queryKey: [...queryKeys.courses.list(org?.slug || ''), 'recent', 8],
    queryFn: () => apiFetch(`${getAPIUrl()}courses/org_slug/${org.slug}/page/1/limit/8`, token),
    enabled: !!org?.slug && !!token,
    staleTime: 60_000,
  })
  const visited = useVisitedCourses(org?.id, session?.data?.user?.id)
  const [courseOrder, setCourseOrder] = useState<string[]>([])
  const courses = keepOrder(courseOrder, recentWithFallback(visited, latestCourses.data ?? [], RECENT_COURSES), (c) => c.course_uuid)
  const nextOrder = courses.map((c) => c.course_uuid)
  if (nextOrder.join() !== courseOrder.join()) setCourseOrder(nextOrder)
  const [coursesOpen, toggleCourses] = useSidebarOpen('courses', true)
  const openCourse = pathname.match(/^\/dash\/courses\/course\/([^/]+)/)?.[1]
  const thumb = (c: { course_uuid: string; name: string; thumbnail_image?: string | null }) => (
    <CourseThumb name={c.name} src={getCourseThumbnailMediaDirectory(org?.org_uuid, c.course_uuid, c.thumbnail_image)} />
  )

  const { available: atlasAvailable } = useAtlasMini()
  const chats = useAtlasSidebarChats()
  const { favorites, isFavorite, toggle: toggleFavorite } = useFavorites()

  if (!org || !session) return null

  const isActivePath = (path: string) => pathname === path || pathname.startsWith(path + '/')
  // The website is part of Home; its page builder lives under the settings.
  const onWebsite = isActivePath('/dash/website') || isActivePath('/dash/org/landing-builder')

  // Optional features: the ones that are on get an entry, the rest are listed
  // under "More".
  const resolved = org?.config?.config?.resolved_features
  const features = OPTIONAL_FEATURES.map((feature) => ({ feature, ...getOptionalFeatureState(resolved?.[feature.key]) }))
  const isOn = (key: OptionalFeatureKey) => features.some((f) => f.feature.key === key && f.status === 'on')

  // ── Pages ────────────────────────────────────────────────────────────────
  // Keys are stored with favorites: don't rename them.
  const page = (key: string, path: string, label: string, icon: PhosphorIcon, show = true, href = path): NavPage => ({ key, path, label, icon, show, href })
  const content = [
    page('assignments', '/dash/assignments', t('common.assignments'), Files),
    page('paths', '/dash/paths', t('paths.title'), Circuitry, isOn('paths')),
    page('library', '/dash/library', t('library.library'), FolderSimple, isOn('folders')),
    page('playgrounds', '/dash/playgrounds', t('common.playgrounds'), Lightning, isOn('playgrounds')),
  ]
  const engage = [
    page('communities', '/dash/communities', t('communities.title'), Garage, isOn('communities')),
    page('podcasts', '/dash/podcasts', t('podcasts.podcasts'), Headphones, isOn('podcasts')),
    page('live_sessions', '/dash/live-sessions', t('live_sessions.title'), VideoCamera, isOn('live_sessions')),
    page('boards', '/dash/boards', t('boards.boards'), ChalkboardSimple, isOn('boards')),
    page('newsletter', '/dash/newsletter', t('newsletter.common.title'), Newspaper, isOrgStaff && isOn('newsletter'), '/dash/newsletter/overview'),
  ]
  const people = [
    page('users', '/dash/users', t('common.users'), Users, canSeeUsers, '/dash/users/settings/users'),
    page('payments', '/dash/payments', t('common.payments'), CurrencyCircleDollar, isOrgStaff && isOn('payments'), '/dash/payments/overview'),
    // Organizations the academy trains, with their own spaces.
    page('companies', '/dash/companies', t('companies.title'), Buildings, isOrgStaff && getDeploymentMode() !== 'oss' && resolved?.company_seats?.enabled === true),
  ]
  // Their rows come from the extension, which also knows who may see them.
  const training = resolved?.required_training?.enabled === true
  const trainingPages = [
    page('training', '/dash/training', t('hr.training.nav'), SealCheck, training, '/dash/training/compliance'),
    page('my_team', '/dash/my-team', t('hr.team.title'), TreeStructure, training),
  ]
  const analytics = page('analytics', '/dash/analytics', t('common.analytics'), ChartBar, isOrgStaff && isOrgAnalyticsAvailable())
  const settings = page('settings', '/dash/org', t('common.settings'), Gear, isOrgStaff, '/dash/org/settings/overview')
  const coursesPage = page('courses', '/dash/courses', t('courses.courses'), BookOpen)
  const onSettings = !onWebsite && (isActivePath('/dash/org') || isActivePath('/dash/developers'))
  const pages = [coursesPage, ...content, ...engage, ...people, ...trainingPages, analytics, settings].filter((p) => p.show)

  const togglePage = (p: NavPage) => toggleFavorite({ kind: 'page', ref: p.key, label: p.label })
  const toggleCourse = (c: RecentCourse) =>
    toggleFavorite({ kind: 'course', ref: c.course_uuid, label: c.name.slice(0, 300), image: c.thumbnail_image ?? null })
  const pageStar = (p: NavPage) => <StarButton name={p.label} starred={isFavorite('page', p.key)} onToggle={() => togglePage(p)} />
  const pageRow = (p: NavPage) => (
    <SidebarRow
      key={p.key}
      href={p.href}
      icon={p.icon}
      label={p.label}
      collapsed={isCollapsed}
      tooltipSide={tooltipSide}
      active={isActivePath(p.path)}
      actions={pageStar(p)}
    />
  )
  const entries = (list: NavPage[]): SidebarEntry[] =>
    list.filter((p) => p.show).map((p) => ({
      key: p.key, href: p.href, label: p.label, icon: p.icon,
      active: isActivePath(p.path), starred: isFavorite('page', p.key), onStar: () => togglePage(p),
    }))
  const isWithin = (list: NavPage[]) => list.some((p) => p.show && isActivePath(p.path))
  const engageEntries = entries(engage)
  const onTraining = isActivePath('/dash/training') || isActivePath('/dash/my-team')

  // ── Favorites ────────────────────────────────────────────────────────────
  const knownCourse = (uuid: string) => [...(latestCourses.data ?? []), ...visited].find((c) => c.course_uuid === uuid)
  const favoriteRows: FavoriteRow[] = [
    ...favorites.flatMap((f): FavoriteRow[] => {
      if (f.kind === 'course') {
        const c = knownCourse(f.ref) ?? { course_uuid: f.ref, name: f.label, thumbnail_image: f.image }
        // The list of recent courses already highlights the one on screen.
        const listed = !isCollapsed && coursesOpen && courses.some((r) => r.course_uuid === f.ref)
        return [{
          key: `course:${f.ref}`, href: courseHref(f.ref), label: c.name, leading: thumb(c),
          active: openCourse === courseId(f.ref) && !listed, onStar: () => toggleCourse(c),
        }]
      }
      const p = pages.find((x) => x.key === f.ref)
      return p ? [{ key: `page:${p.key}`, href: p.href, label: p.label, icon: p.icon, active: false, onStar: () => togglePage(p) }] : []
    }),
    ...chats.favorites.map((c) => ({
      key: `chat:${c.uuid}`, href: c.href, label: c.title, icon: ChatCircleText,
      active: c.active && !chats.recent.some((r) => r.uuid === c.uuid), onStar: c.toggleFavorite, onClick: c.onOpen,
    })),
  ]

  // On the Atlas page the bar takes a darker shade of that page's own color.
  const isOnAtlas = atlasAvailable && isActivePath('/dash/atlas')
  // Collapsed-rail tooltips open toward the content.
  const tooltipSide = i18n.dir?.(i18n.language) === 'rtl' ? 'left' : 'right'
  const showUpgrade = isMultiOrgModeEnabled() && plan === 'free' && !isCollapsed && canManageOrg
  const inCourses = isActivePath('/dash/courses')
  const courseListed = !!openCourse && courses.some((c) => courseId(c.course_uuid) === openCourse)

  return (
    <TooltipProvider delayDuration={0}>
      <nav
        {...navPrefetch}
        ref={navRef}
        aria-label={t('dashboard.nav.sidebar_navigation')}
        style={{ width: isCollapsed ? SIDEBAR_COLLAPSED_WIDTH : sidebarPrefs.width }}
        className={cn(
          'isolate sticky top-0 z-10 flex h-screen shrink-0 flex-col bg-[var(--lh-bar)] text-white',
          animateWidth && !resizing && 'transition-[width] duration-200 ease-lh-out',
          // lh-dash-sidebar: in dark mode it takes the page color (styles/dark.css).
          'lh-dash-nav [--lh-edge:rgb(0_0_0/0.14)]',
          isOnAtlas ? '[--lh-bar:#05040c]' : 'lh-dash-sidebar [--lh-bar:#0f0f10]',
        )}
      >
        <Backdrop at="top" />
        {/* The upgrade box brings its own pattern. */}
        {!showUpgrade && <Backdrop at="bottom" />}

        <PageFrame />
        {/* While a page loads, light moves down the edge (styles/globals.css). */}
        <div aria-hidden="true" className="lh-page-light" />

        {/* Clips labels while the width animates; the resize handle and the
            flyouts sit outside it. */}
        <div className="flex min-h-0 w-full flex-1 flex-col overflow-hidden">
          <SidebarHeader collapsed={isCollapsed} onCollapse={() => setSidebarPrefs({ collapsed: true })}>
            {/* Setup progress runs along the header's bottom edge. */}
            {showOnboarding && (
              <>
                <div className="absolute -bottom-px end-0 start-0 h-[2px] bg-indigo-500/15" />
                <motion.div
                  className="absolute -bottom-px start-0 h-[2px] rounded-e-full"
                  style={{
                    background: 'linear-gradient(90deg, #6366f1 0%, #8b5cf6 55%, #a855f7 100%)',
                    boxShadow: '0 0 6px rgba(139,92,246,0.85), 0 0 14px rgba(168,85,247,0.55), 0 0 2px rgba(99,102,241,0.9)',
                  }}
                  initial={false}
                  animate={{ width: `${Math.max(onboarding.progress * 100, 6)}%` }}
                  transition={{ duration: 0.5, ease: 'easeOut' }}
                />
              </>
            )}
          </SidebarHeader>

          {/* Rows fade out at both ends instead of being cut off.
              No `overscroll-contain`: it stops the wheel from scrolling the page
              over the sidebar even when the list fits. */}
          <div className={cn('min-h-0 flex-1 overflow-y-auto pb-8 pt-2 scrollbar-hide [mask-image:linear-gradient(to_bottom,transparent,black_8px,black_calc(100%_-_32px),transparent)]', isCollapsed ? 'px-2.5' : 'px-3')}>
            {showOnboarding && <div className="mb-2"><OnboardingSidebarBox /></div>}

            <AdminAuthorization authorizationMode="component">
              <div className="flex flex-col gap-0.5">
                {isCollapsed && <CommandPaletteTrigger side={tooltipSide} className="h-9 w-full rounded-[10px]" />}
                <SidebarRow
                  href="/dash"
                  icon={House}
                  label={t('common.home')}
                  collapsed={isCollapsed}
                  tooltipSide={tooltipSide}
                  active={pathname === '/dash' || pathname === '/dash/' || onWebsite}
                  onClick={() => track(AnalyticsEvent.DashboardNavClicked, { section: 'home' })}
                />
                <AtlasNavItem isCollapsed={isCollapsed} isActive={isActivePath('/dash/atlas')} navRef={navRef} />
              </div>

              {/* Favorites */}
              {isCollapsed ? (
                favoriteRows.length > 0 && (
                  <SidebarSection label={t('dashboard.nav.favorites')} collapsed>
                    <HoverMenu
                      anchorRef={navRef}
                      content={
                        <SidebarFlyout label={t('dashboard.nav.favorites')}>
                          {favoriteRows.map((f) => (
                            <SidebarFlyoutLink key={f.key} href={f.href} icon={f.icon} leading={f.leading} label={f.label} active={f.active} onClick={f.onClick} />
                          ))}
                        </SidebarFlyout>
                      }
                    >
                      <SidebarRow icon={Star} label={t('dashboard.nav.favorites')} collapsed hasMenu onClick={expand} />
                    </HoverMenu>
                  </SidebarSection>
                )
              ) : (
                <div role="group" aria-label={t('dashboard.nav.favorites')} className="flex flex-col gap-0.5">
                  <div aria-hidden="true" className="select-none truncate px-2.5 pb-1.5 pt-5 text-xs font-medium text-white/35">{t('dashboard.nav.favorites')}</div>
                  {favoriteRows.length === 0 && (
                    <p className="flex h-8 items-center gap-3 px-2.5 text-[12.5px] text-white/35">
                      <span className="flex size-[18px] shrink-0 items-center justify-center"><Star aria-hidden="true" size={15} /></span>
                      <span className="truncate">{t('dashboard.nav.favorites_empty')}</span>
                    </p>
                  )}
                  {favoriteRows.map((f) => (
                    <SidebarRow
                      key={f.key}
                      href={f.href}
                      icon={f.icon}
                      leading={f.leading}
                      label={f.label}
                      active={f.active}
                      onClick={f.onClick}
                      actions={<StarButton name={f.label} starred onToggle={f.onStar} />}
                    />
                  ))}
                </div>
              )}

              <SidebarSection label={t('dashboard.nav.section_content')} collapsed={isCollapsed}>
                <div>
                  <HoverMenu
                    anchorRef={navRef}
                    content={
                      (isCollapsed || !coursesOpen) && courses.length > 0 ? (
                        <SidebarFlyout label={t('courses.courses')}>
                          {courses.map((c) => (
                            <SidebarFlyoutLink key={c.course_uuid} href={courseHref(c.course_uuid)} leading={thumb(c)} label={c.name} active={courseId(c.course_uuid) === openCourse} />
                          ))}
                        </SidebarFlyout>
                      ) : null
                    }
                  >
                    <SidebarRow
                      href="/dash/courses"
                      icon={BookOpen}
                      label={coursesPage.label}
                      collapsed={isCollapsed}
                      hasMenu={courses.length > 0}
                      tooltipSide={tooltipSide}
                      active={inCourses && (isCollapsed || !coursesOpen || !courseListed)}
                      within={inCourses}
                      open={coursesOpen}
                      onToggle={courses.length > 0 ? toggleCourses : undefined}
                      actions={pageStar(coursesPage)}
                    />
                  </HoverMenu>
                  {!isCollapsed && (courses.length > 0 || latestCourses.isPending) && (
                    <SidebarSubList open={coursesOpen} label={t('courses.courses')}>
                      {courses.length === 0 && <SidebarSubSkeleton rows={RECENT_COURSES} />}
                      {courses.map((c) => (
                        <SidebarSubRow
                          key={c.course_uuid}
                          href={courseHref(c.course_uuid)}
                          leading={thumb(c)}
                          label={c.name}
                          title={c.name}
                          active={courseId(c.course_uuid) === openCourse}
                          starred={isFavorite('course', c.course_uuid)}
                          onStar={() => toggleCourse(c)}
                        />
                      ))}
                    </SidebarSubList>
                  )}
                </div>
                {content.filter((p) => p.show).map(pageRow)}
              </SidebarSection>

              <SidebarSection collapsed={isCollapsed}>
                {/* One page doesn't need a group around it. */}
                {engageEntries.length === 1 && engage.filter((p) => p.show).map(pageRow)}
                {engageEntries.length > 1 && (
                  <SidebarGroup
                    id="engage"
                    label={t('dashboard.nav.section_engage')}
                    icon={Megaphone}
                    entries={engageEntries}
                    active={isWithin(engage)}
                    collapsed={isCollapsed}
                    navRef={navRef}
                    onExpand={expand}
                  />
                )}
                {canSeeUsers ? (
                  <SidebarGroup
                    id="people"
                    label={t('dashboard.nav.section_people')}
                    icon={Briefcase}
                    entries={entries(people)}
                    active={isWithin(people) || onTraining}
                    collapsed={isCollapsed}
                    navRef={navRef}
                    onExpand={expand}
                    extraRows={<TrainingNavItems NavRow={SidebarSubRow} collapsed={false} isActivePath={isActivePath} />}
                    extraLinks={<TrainingNavItems NavRow={SidebarFlyoutLink} collapsed={false} isActivePath={isActivePath} />}
                  />
                ) : (
                  <TrainingNavItems NavRow={SidebarRow} collapsed={isCollapsed} tooltipSide={tooltipSide} isActivePath={isActivePath} />
                )}
                <SidebarMoreFeatures navRef={navRef} collapsed={isCollapsed} features={features} canManage={canManageOrg} />
              </SidebarSection>
            </AdminAuthorization>
          </div>

          <AdminAuthorization authorizationMode="component">
            {(analytics.show || settings.show) && (
              <div className={cn('flex shrink-0 flex-col gap-0.5 pb-2.5 pt-2', isCollapsed ? 'px-2.5' : 'px-3', noCourseYet && 'opacity-50 transition-opacity focus-within:opacity-100 hover:opacity-100')}>
                {analytics.show && pageRow(analytics)}
                {settings.show && <SidebarSettings navRef={navRef} collapsed={isCollapsed} active={onSettings} actions={pageStar(settings)} />}
              </div>
            )}
          </AdminAuthorization>

          {/* Hidden while the setup checklist is open: it already links to the plans. */}
          {showUpgrade && !setupOpen && <SidebarUpgradeBox />}
          <SidebarFooter navRef={navRef} collapsed={isCollapsed} tooltipSide={tooltipSide} onExpand={expand} />
        </div>

        <SidebarResizeHandle navRef={navRef} prefs={sidebarPrefs} onDraggingChange={setResizing} />
      </nav>
    </TooltipProvider>
  )
}

export default DashLeftMenu
