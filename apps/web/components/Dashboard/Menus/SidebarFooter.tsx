'use client'
import React, { useState } from 'react'
import dynamic from 'next/dynamic'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import {
  Book, CaretUpDown, ChatCircleDots, Check, Gear, GitPullRequest, Globe, Moon, ShoppingBag, SidebarSimple, SignOut, Sun,
} from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { changeLanguage } from '@/lib/i18n'
import { AVAILABLE_LANGUAGES } from '@/lib/languages'
import { getLearnHouseVersion } from '@/lib/version'
import { CONTRIBUTING_URL, COPYRIGHT, LICENSE_URL, softwareNotice } from '@/lib/copyright'
import { useOrg } from '@components/Contexts/OrgContext'
import { signOut } from '@components/Contexts/AuthContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useColorScheme } from '@components/Contexts/ColorSchemeContext'
import { getUriWithOrg } from '@services/config/config'
import { usePlan } from '@components/Hooks/usePlan'
import UserAvatar from '@components/Objects/UserAvatar'
import { DiscordIcon } from '@components/Objects/Icons/DiscordIcon'
import { FeedbackModal } from '@components/Objects/Modals/FeedbackModal'
import { HoverMenu, HoverMenuContent, HoverMenuItem, HoverMenuLabel, HoverMenuSeparator } from '@components/ui/hover-menu'
import { FOCUS_RING, MENU_ITEM_CLASS, SidebarIconButton, SidebarLabel, SidebarTooltip, type TooltipSide } from './sidebarKit'

// The dashboard bell; its dropdown loads on first open.
const NotificationBell = dynamic(() => import('@components/Notifications/NotificationBell'), { ssr: false })

const ICON_BUTTON = cn(
  'flex size-9 shrink-0 items-center justify-center rounded-[10px] text-white/50 transition-colors hover:bg-white/[0.06] hover:text-white',
  FOCUS_RING,
)
const VERSION_BADGE = 'flex min-w-0 items-center gap-1 rounded-md px-1.5 text-[10.5px] font-medium leading-[18px] tabular-nums transition-colors'
const MODIFIED_BADGE = cn(VERSION_BADGE, 'bg-amber-300/10 text-amber-200/70')
const MENU_BUTTON = cn(MENU_ITEM_CLASS, 'w-[calc(100%-0.5rem)]')

/** The member, with everything about them and about LearnHouse in one menu. */
export default function SidebarFooter({ navRef, collapsed, tooltipSide, onExpand }: {
  navRef: React.RefObject<HTMLElement | null>
  collapsed: boolean
  tooltipSide: TooltipSide
  onExpand: () => void
}) {
  const { t, i18n } = useTranslation()
  const org = useOrg() as any
  const user = (useLHSession() as any)?.data?.user
  const { colorScheme, toggleColorScheme } = useColorScheme()
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const version = getLearnHouseVersion()
  const community = usePlan() === 'oss'
  const name = [user?.first_name, user?.last_name].filter(Boolean).join(' ').trim() || user?.username
  const language = i18n.language.split('-')[0]

  return (
    <div className={cn('shrink-0 border-t border-white/[0.07]', collapsed ? 'px-2 py-2.5' : 'px-2.5 pb-2 pt-2.5')}>
      <div className={cn('flex items-center', collapsed ? 'flex-col-reverse gap-1' : 'gap-0.5')}>
        <div className={collapsed ? '' : 'min-w-0 flex-1'}>
          <HoverMenu
            anchorRef={navRef}
            align="end"
            content={
              <HoverMenuContent className="max-h-[85vh] w-64 overflow-y-auto rounded-xl">
                <div className="px-3.5 pb-1.5 pt-2">
                  <p className="flex"><SidebarLabel className="text-sm font-semibold text-white/90">{name}</SidebarLabel></p>
                  <p className="mt-0.5 truncate text-xs text-white/40">{user?.email}</p>
                </div>
                <HoverMenuSeparator />
                <HoverMenuItem asChild>
                  <Link href="/account/general" className={MENU_ITEM_CLASS}>
                    <Gear size={16} weight="duotone" />
                    <span>{t('common.settings')}</span>
                  </Link>
                </HoverMenuItem>
                <HoverMenuItem asChild>
                  <Link href={getUriWithOrg(org?.slug, '/account/purchases')} className={MENU_ITEM_CLASS}>
                    <ShoppingBag size={16} weight="duotone" />
                    <span>{t('account.purchases')}</span>
                  </Link>
                </HoverMenuItem>
                <HoverMenuItem asChild>
                  <button type="button" onClick={toggleColorScheme} className={MENU_BUTTON} data-testid="dash-theme-toggle">
                    {colorScheme === 'dark' ? <Sun size={16} weight="duotone" /> : <Moon size={16} weight="duotone" />}
                    <span>{colorScheme === 'dark' ? t('common.switch_to_light') : t('common.switch_to_dark')}</span>
                  </button>
                </HoverMenuItem>
                <HoverMenuSeparator />
                <HoverMenuItem asChild>
                  <a href="https://docs.learnhouse.app" target="_blank" rel="noopener noreferrer" className={MENU_ITEM_CLASS}>
                    <Book size={16} weight="duotone" />
                    <span>{t('common.help_menu.documentation')}</span>
                  </a>
                </HoverMenuItem>
                <HoverMenuItem asChild>
                  <a href="https://learnhouse.app" target="_blank" rel="noopener noreferrer" className={MENU_ITEM_CLASS}>
                    <Globe size={16} weight="duotone" />
                    <span>{t('common.help_menu.website')}</span>
                  </a>
                </HoverMenuItem>
                <HoverMenuItem asChild>
                  <a href="http://learnhouse.to/discord" target="_blank" rel="noopener noreferrer" className={MENU_ITEM_CLASS}>
                    <DiscordIcon size={16} />
                    <span>{t('common.help_menu.discord')}</span>
                  </a>
                </HoverMenuItem>
                <HoverMenuItem asChild>
                  <button type="button" onClick={() => setFeedbackOpen(true)} className={MENU_BUTTON}>
                    <ChatCircleDots size={16} weight="duotone" />
                    <span>{t('common.help_menu.report_feedback')}</span>
                  </button>
                </HoverMenuItem>
                <HoverMenuSeparator />
                <HoverMenuItem asChild>
                  <button
                    type="button"
                    onClick={() => signOut({ redirect: true, callbackUrl: getUriWithOrg(org?.slug, '/login') })}
                    className={cn(MENU_BUTTON, 'text-red-500 hover:text-red-400')}
                  >
                    <SignOut size={16} weight="duotone" data-dir-flip="" />
                    <span>{t('user.sign_out')}</span>
                  </button>
                </HoverMenuItem>
              </HoverMenuContent>
            }
          >
            <button
              type="button"
              aria-label={t('dashboard.nav.open_account_menu')}
              className={cn('flex w-full items-center rounded-[10px] p-1.5 text-white/80 transition-colors hover:bg-white/[0.05] hover:text-white', FOCUS_RING, !collapsed && 'gap-2.5')}
            >
              <span className="shrink-0"><UserAvatar width={26} rounded="rounded-full" shadow="shadow-none" /></span>
              {!collapsed && (
                <>
                  <SidebarLabel className="text-[13.5px] font-medium">{name}</SidebarLabel>
                  <CaretUpDown aria-hidden="true" size={12} weight="bold" className="shrink-0 text-white/35" />
                </>
              )}
            </button>
          </HoverMenu>
        </div>

        <HoverMenu
          anchorRef={navRef}
          align="end"
          content={
            <HoverMenuContent className="max-h-96 w-56 overflow-y-auto rounded-xl scrollbar-hide">
              <HoverMenuLabel className="px-3.5 text-white/40">{t('common.language')}</HoverMenuLabel>
              {AVAILABLE_LANGUAGES.map((l) => (
                <HoverMenuItem key={l.code} asChild>
                  <button type="button" onClick={() => changeLanguage(l.code)} className={MENU_BUTTON}>
                    <span className="min-w-0 flex-1 text-start">
                      <span className="block truncate font-medium">{l.nativeName}</span>
                      <span className="block truncate text-xs text-white/40">{t(l.translationKey)}</span>
                    </span>
                    {l.code === language && <Check size={14} weight="bold" className="shrink-0 text-green-500" />}
                  </button>
                </HoverMenuItem>
              ))}
            </HoverMenuContent>
          }
        >
          <button type="button" aria-label={t('dashboard.nav.open_language_menu')} className={ICON_BUTTON}>
            <Globe size={18} weight="duotone" />
          </button>
        </HoverMenu>

        {/* What needs an admin's attention; it opens past the sidebar's edge. */}
        <NotificationBell
          audience="admin"
          side={tooltipSide}
          align="end"
          iconSize={18}
          iconWeight="duotone"
          badgeRing="ring-[#0f0f10]"
          badgeClass="-top-0.5 -end-0.5"
          escape="nav"
          tooltipSide={tooltipSide}
          className={ICON_BUTTON}
        />
        {collapsed && (
          <SidebarTooltip label={t('common.expand')} side={tooltipSide}>
            <SidebarIconButton size="md" label={t('dashboard.nav.expand_sidebar')} onClick={onExpand} className="size-9">
              <SidebarSimple size={18} weight="regular" data-dir-flip="" />
            </SidebarIconButton>
          </SidebarTooltip>
        )}
      </div>
      {/* Which version this is: a quiet badge that links to the release notes.
          A community build with its own changes gets a second one that links to
          the contributing guide. */}
      {!collapsed && (
        <div className="mx-1.5 mb-1 mt-2 flex items-center gap-1">
          <a
            href={version.releaseUrl}
            target="_blank"
            rel="noopener noreferrer"
            title={version.buildFull ? `LearnHouse ${version.version} (${version.buildFull})` : `LearnHouse ${version.version}`}
            className={cn(VERSION_BADGE, 'bg-white/[0.06] text-white/40 hover:bg-white/10 hover:text-white/70', FOCUS_RING)}
          >
            <span className="truncate">{version.label}</span>
          </a>
          {version.modified && (community ? (
            <a
              href={CONTRIBUTING_URL}
              target="_blank"
              rel="noopener noreferrer"
              className={cn(MODIFIED_BADGE, 'shrink-0 hover:bg-amber-300/20 hover:text-amber-200', FOCUS_RING)}
            >
              <GitPullRequest aria-hidden="true" size={11} weight="bold" />
              {t('common.modified_build')}
            </a>
          ) : (
            <span className={cn(MODIFIED_BADGE, 'shrink-0')}>{t('common.modified_build')}</span>
          ))}
        </div>
      )}
      {!collapsed && (
        community ? (
          <a
            href={LICENSE_URL}
            target="_blank"
            rel="noopener noreferrer"
            title={softwareNotice('oss')}
            className={cn('block truncate rounded-md px-1.5 pb-0.5 text-[10px] leading-4 text-white/25 transition-colors hover:text-white/60', FOCUS_RING)}
          >
            {COPYRIGHT}
          </a>
        ) : (
          <p title={COPYRIGHT} className="truncate px-1.5 pb-0.5 text-[10px] leading-4 text-white/25">{COPYRIGHT}</p>
        )
      )}

      <FeedbackModal open={feedbackOpen} onOpenChange={setFeedbackOpen} theme="dark" userName={user?.username} userEmail={user?.email} />
    </div>
  )
}
