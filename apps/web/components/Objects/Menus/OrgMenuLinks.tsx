import { useOrg } from '@components/Contexts/OrgContext'
import { getUriWithOrg } from '@services/config/config'
import { Books, FolderSimple, Headphones, Lightning, ShoppingBag, Circuitry, VideoCamera, Garage, ChalkboardSimple } from '@phosphor-icons/react'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { menuIcon } from '@components/Objects/Menus/menuIcons'
import Link from 'next/link'
import { isClientRenderedLearnerRoute } from '@/lib/query/learnerQueries'
import { useTranslation } from 'react-i18next'
import { getMenuColorClasses } from '@services/utils/ts/colorUtils'
import { ShortcutHint } from '@components/Objects/Shortcuts/ShortcutHint'
import { sitePages } from '@/lib/site-search/registry'

// Chord per builtin menu entry, read from the same registry the palette uses.
const CHORD_BY_TYPE: Record<string, string | undefined> = Object.fromEntries(
  sitePages.filter((p) => p.menuType && p.shortcut).map((p) => [p.menuType as string, p.shortcut]),
)

type Builtin = { feature: string; link: string; labelKey: string; Icon: any; requiresAuth?: boolean }

const BUILTIN: Record<string, Builtin> = {
  courses: { feature: 'courses', link: '/courses', labelKey: 'courses.courses', Icon: Books },
  paths: { feature: 'paths', link: '/paths', labelKey: 'paths.title', Icon: Circuitry },
  library: { feature: 'folders', link: '/library', labelKey: 'library.library', Icon: FolderSimple },
  podcasts: { feature: 'podcasts', link: '/podcasts', labelKey: 'podcasts.podcasts', Icon: Headphones },
  live: { feature: 'live_sessions', link: '/live', labelKey: 'live_sessions.nav', Icon: VideoCamera },
  communities: { feature: 'communities', link: '/communities', labelKey: 'communities.title', Icon: Garage },
  playgrounds: { feature: 'playgrounds', link: '/playgrounds', labelKey: 'common.playgrounds', Icon: Lightning },
  boards: { feature: 'boards', link: '/boards', labelKey: 'common.boards', Icon: ChalkboardSimple, requiresAuth: true },
  store: { feature: 'payments', link: '/store', labelKey: 'common.store', Icon: ShoppingBag },
}

// Default order when an org has no custom menu config.
const DEFAULT_ORDER = ['courses', 'paths', 'library', 'podcasts', 'live', 'communities', 'playgrounds', 'boards', 'store']

// Builtins added after orgs started saving custom menus. A saved menu predates
// them, so they are appended (as the menu editor does) instead of staying hidden.
const LATE_BUILTINS = ['boards']

export type OrgMenuItem = {
  key: string
  label: string
  Icon: any
  href: string
  external: boolean
  shortcut?: string
}

/**
 * The org's navigation entries: its custom menu config when it has one, else
 * the enabled features in the default order. Shared by the desktop header and
 * the phone tab bar / More sheet so both always list the same pages.
 */
export function useOrgMenuItems(orgslug: string): OrgMenuItem[] {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const isAuthenticated = session?.status === 'authenticated'

  const rf = org?.config?.config?.resolved_features
  const isEnabled = (feature: string) => rf?.[feature]?.enabled === true

  const configItems: any[] | undefined =
    org?.config?.config?.customization?.menu?.items ?? org?.config?.config?.general?.menu?.items

  // Build the items to render (config-driven, else feature-driven defaults)
  const source =
    configItems && configItems.length
      ? [
          ...[...configItems].sort((a, b) => (a.order ?? 0) - (b.order ?? 0)),
          ...LATE_BUILTINS.filter((type) => !configItems.some((it) => it.type === type)).map((type) => ({
            type,
            enabled: true,
            label: '',
            url: '',
          })),
        ]
      : DEFAULT_ORDER.map((type, i) => ({ type, enabled: true, order: i, label: '', url: '' }))

  return source
    .map((item: any) => {
      if (item.type === 'custom') {
        if (!item.enabled || !item.url) return null
        const external = /^https?:\/\//i.test(item.url)
        return {
          key: `custom-${item.url}`,
          label: item.label || item.url,
          Icon: menuIcon(item.icon),
          href: external ? item.url : getUriWithOrg(orgslug, item.url),
          external,
        }
      }
      const meta = BUILTIN[item.type]
      if (!meta) return null
      if (!item.enabled) return null
      if (!isEnabled(meta.feature)) return null // plan/feature gating
      if (meta.requiresAuth && !isAuthenticated) return null
      return {
        key: item.type,
        label: item.label || t(meta.labelKey),
        Icon: meta.Icon,
        href: getUriWithOrg(orgslug, meta.link),
        external: false,
        shortcut: CHORD_BY_TYPE[item.type],
      }
    })
    .filter(Boolean) as OrgMenuItem[]
}

function MenuLinks(props: { orgslug: string; primaryColor?: string }) {
  const { t } = useTranslation()
  const colors = getMenuColorClasses(props.primaryColor || '')
  const rendered = useOrgMenuItems(props.orgslug)

  return (
    <div className="ps-1">
      <ul className="flex space-x-4 min-[1440px]:space-x-5">
        {rendered.map((it) => {
          // Icons only below 1440px: with labels, a full menu pushes the search
          // and account controls out of a small laptop's header. The <li> is
          // the list's direct child and holds the link (not the other way
          // round), so screen readers announce a list of N links.
          const content = (
            <span className={`flex space-x-2 items-center ${colors.text} font-semibold`}>
              <it.Icon size={20} weight="fill" aria-hidden /> <span className="sr-only min-[1440px]:not-sr-only">{it.label}</span>
            </span>
          )
          if (it.external) {
            return (
              <li key={it.key} className="flex items-center" title={it.label}>
                <a href={it.href} target="_blank" rel="noopener noreferrer">{content}</a>
              </li>
            )
          }
          // Pages whose body loads its own data are prefetched in full, so
          // the click needs no server round trip; the rest keep the default.
          const link = <Link href={it.href} prefetch={isClientRenderedLearnerRoute(it.href) ? true : undefined}>{content}</Link>
          return (
            <li key={it.key} className="flex items-center" title={it.label}>
              {it.shortcut ? (
                <ShortcutHint label={t('shortcuts.go_to', { page: it.label })} keys={it.shortcut}>
                  {link}
                </ShortcutHint>
              ) : (
                link
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

export default MenuLinks
