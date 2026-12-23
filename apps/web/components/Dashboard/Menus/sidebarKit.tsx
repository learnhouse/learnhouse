'use client'
import React from 'react'
import Link, { useLinkStatus } from 'next/link'
import { CaretDown, Star } from '@phosphor-icons/react'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'
import { createLocalStore, useLocalStore } from '@/lib/dash/localStore'
import { Tooltip, TooltipContent, TooltipTrigger } from '@components/ui/tooltip'

// The building blocks of the dashboard sidebar. A row is a link with quiet
// buttons at its end (star, new, caret); a list under a row hangs from a thin
// line. Extensions that add rows (Atlas, training) use the same pieces.

export const FOCUS_RING = 'outline-none focus-visible:ring-2 focus-visible:ring-white/25'
export const TOOLTIP_CLASS =
  'z-tooltip bg-[#1a1a1b] border-white/10 text-white text-xs px-2 py-1 shadow-lg shadow-black/20'
export const MENU_ITEM_CLASS =
  'flex items-center gap-2.5 mx-1 px-2.5 py-2 rounded-md text-[13px] text-white/70 hover:text-white hover:bg-white/[0.08] cursor-pointer transition-colors'

const ROW_SURFACE = 'group/row relative flex w-full items-center rounded-[10px] transition-colors duration-150'
const surface = (active: boolean) =>
  active ? 'bg-white/[0.08] text-white' : 'text-white/70 hover:bg-white/[0.05] hover:text-white'
// Out of the way until the row is hovered or focused.
const ON_HOVER = 'hidden group-hover/row:flex group-focus-within/row:flex'

export type TooltipSide = 'left' | 'right'

export function SidebarTooltip({ label, side = 'right', children }: {
  label: React.ReactNode
  side?: TooltipSide | 'top' | 'bottom'
  children: React.ReactElement
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side={side} className={TOOLTIP_CLASS}>{label}</TooltipContent>
    </Tooltip>
  )
}

/** A small icon button inside a row, or in the header. */
export const SidebarIconButton = React.forwardRef<
  HTMLButtonElement,
  React.ButtonHTMLAttributes<HTMLButtonElement> & { label: string; size?: 'sm' | 'md' }
>(({ label, size = 'sm', className, children, ...rest }, ref) => (
  <button
    ref={ref}
    type="button"
    aria-label={label}
    {...rest}
    className={cn(
      'flex shrink-0 items-center justify-center rounded-md text-white/40 transition-colors hover:bg-white/[0.08] hover:text-white',
      size === 'sm' ? 'size-6' : 'size-8 rounded-lg',
      FOCUS_RING,
      className,
    )}
  >
    {children}
  </button>
))
SidebarIconButton.displayName = 'SidebarIconButton'

/** Adds the row it sits on to the favorites, or takes it out. */
export function StarButton({ name, starred, onToggle }: { name: string; starred: boolean; onToggle: () => void }) {
  const { t } = useTranslation()
  const label = t(starred ? 'dashboard.nav.remove_favorite' : 'dashboard.nav.add_favorite', { name })
  return (
    <SidebarIconButton label={label} title={label} aria-pressed={starred} onClick={onToggle} className={starred ? 'text-amber-300 hover:text-amber-200' : ''}>
      <Star size={13} weight={starred ? 'fill' : 'bold'} />
    </SidebarIconButton>
  )
}

function CaretButton({ open, name, onToggle }: { open: boolean; name: string; onToggle: () => void }) {
  const { t } = useTranslation()
  return (
    <SidebarIconButton
      label={t(open ? 'dashboard.nav.hide_items' : 'dashboard.nav.show_items', { name })}
      aria-expanded={open}
      onClick={onToggle}
      className="text-white/30"
    >
      <Caret open={open} />
    </SidebarIconButton>
  )
}

const Caret = ({ open }: { open: boolean }) => (
  <CaretDown
    aria-hidden="true"
    size={10}
    weight="fill"
    className={cn('transition-transform duration-200 motion-reduce:transition-none', !open && '-rotate-90 rtl:rotate-90')}
  />
)

export interface SidebarRowProps {
  href?: string
  icon?: PhosphorIcon
  /** Shown instead of the icon (a course picture). */
  leading?: React.ReactNode
  label: string
  ariaLabel?: string
  collapsed?: boolean
  active?: boolean
  /** Something in its list is open: brighter, without the pill. */
  within?: boolean
  tooltipSide?: TooltipSide
  /** The collapsed row opens a flyout, which names it already. */
  hasMenu?: boolean
  /** Always visible at the end of the row. */
  trailing?: React.ReactNode
  /** Visible on hover and focus. */
  actions?: React.ReactNode
  /** Makes the row the head of a list. Without `href` the whole row toggles it. */
  open?: boolean
  onToggle?: () => void
  onClick?: (_e: React.MouseEvent<HTMLElement>) => void
}

/** A name in its own direction, cut at its end, at the start of the row: a
 *  Latin title in an Arabic sidebar still lines up with the others. */
export function SidebarLabel({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <span className="flex min-w-0 flex-1">
      <span dir="auto" className={cn('truncate', className)}>{children}</span>
    </span>
  )
}

/** Lights the row up as soon as it is clicked, while its page loads. */
function RowPending() {
  const { pending } = useLinkStatus()
  return (
    <span
      aria-hidden="true"
      className={cn('pointer-events-none absolute inset-0 rounded-[inherit] bg-white/[0.07] transition-opacity duration-150', pending ? 'opacity-100' : 'opacity-0')}
    />
  )
}

export function SidebarRow({
  href, icon: Icon, leading, label, ariaLabel, collapsed = false, active = false, within = false,
  tooltipSide = 'right', hasMenu, trailing, actions, open, onToggle, onClick,
}: SidebarRowProps) {
  const togglesAll = !href && !!onToggle
  const inner = (
    <>
      <span className="flex size-[18px] shrink-0 items-center justify-center">
        {leading ?? (Icon && (
          <Icon
            size={collapsed ? 19 : 17}
            weight="fill"
            className={cn('transition-colors', active || within ? 'text-white/90' : 'text-white/45 group-hover/row:text-white/75')}
          />
        ))}
      </span>
      {!collapsed && <SidebarLabel>{label}</SidebarLabel>}
    </>
  )
  const className = cn(
    'flex min-w-0 flex-1 items-center rounded-[10px] text-[13.5px] font-medium',
    FOCUS_RING,
    collapsed ? 'h-(--lh-row) justify-center' : 'h-(--lh-row) gap-3 ps-2.5 pe-2',
  )
  const main = href ? (
    // Full prefetch: dashboard pages are dynamic, so the default would only
    // fetch the route shell and the click would still wait on the server.
    <Link href={href} prefetch aria-label={ariaLabel ?? label} aria-current={active ? 'page' : undefined} onClick={onClick} className={className}>
      <RowPending />
      {inner}
    </Link>
  ) : (
    <button type="button" aria-label={ariaLabel ?? label} aria-expanded={togglesAll && !collapsed ? open : undefined} onClick={onClick ?? onToggle} className={className}>
      {inner}
      {togglesAll && !collapsed && <span className="flex size-6 items-center justify-center text-white/30"><Caret open={!!open} /></span>}
    </button>
  )

  return (
    <div className={cn(ROW_SURFACE, surface(active), within && !active && 'text-white')}>
      {collapsed && !hasMenu ? <SidebarTooltip label={label} side={tooltipSide}>{main}</SidebarTooltip> : main}
      {!collapsed && (trailing || actions || (href && onToggle)) && (
        <span className="flex shrink-0 items-center gap-0.5 pe-2">
          {actions && <span className={cn(ON_HOVER, 'items-center gap-0.5')}>{actions}</span>}
          {trailing}
          {href && onToggle && <CaretButton open={!!open} name={label} onToggle={onToggle} />}
        </span>
      )}
    </div>
  )
}

/** The list under a row. It stays mounted so opening it can animate. */
export function SidebarSubList({ open, label, children }: { open: boolean; label: string; children: React.ReactNode }) {
  return (
    <div
      inert={!open}
      className={cn(
        'grid transition-[grid-template-rows,opacity] duration-200 ease-lh-out motion-reduce:transition-none',
        open ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0',
      )}
    >
      <div role="group" aria-label={label} className="min-h-0 overflow-hidden">
        {/* A short window shows two, so the pages below stay in view. */}
        <div className="my-1 ms-[18.5px] flex flex-col gap-0.5 border-s border-white/[0.09] ps-2.5 [@media(max-height:1080px)]:[&>*:nth-child(n+3):not(:has([aria-current]))]:hidden">{children}</div>
      </div>
    </div>
  )
}

export function SidebarSubRow({ href, icon: Icon, leading, label, active = false, starred, onStar, onClick, title }: {
  href: string
  icon?: PhosphorIcon
  leading?: React.ReactNode
  label: string
  active?: boolean
  starred?: boolean
  /** Shows the star on hover. */
  onStar?: () => void
  onClick?: (_e: React.MouseEvent<HTMLElement>) => void
  title?: string
}) {
  return (
    <div className={cn(ROW_SURFACE, 'rounded-lg', surface(active))}>
      <Link
        href={href}
        prefetch={false}
        title={title}
        aria-current={active ? 'page' : undefined}
        onClick={onClick}
        className={cn('flex h-(--lh-sub) min-w-0 flex-1 items-center gap-2.5 rounded-lg ps-2 pe-2 text-[13px]', FOCUS_RING)}
      >
        <RowPending />
        {(leading || Icon) && (
          <span className="flex size-[18px] shrink-0 items-center justify-center">
            {leading ?? (Icon && <Icon size={15} weight="fill" className={active ? 'text-white/90' : 'text-white/40 group-hover/row:text-white/70'} />)}
          </span>
        )}
        <SidebarLabel>{label}</SidebarLabel>
      </Link>
      {onStar && (
        <span className={cn(ON_HOVER, 'shrink-0 pe-1')}>
          <StarButton name={label} starred={!!starred} onToggle={onStar} />
        </span>
      )}
    </div>
  )
}

/** Stands in for the rows of a list that is loading. */
export function SidebarSubSkeleton({ rows }: { rows: number }) {
  return (
    <div aria-hidden="true" className="flex flex-col gap-0.5">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex h-(--lh-sub) items-center gap-2.5 ps-2 pe-6">
          <span className="size-[18px] shrink-0 rounded-[5px] bg-white/[0.06]" />
          <span className="h-2 rounded-full bg-white/[0.06]" style={{ width: `${78 - (i % 3) * 16}%` }} />
        </div>
      ))}
    </div>
  )
}

/** Rows under a small title. Collapsed, the title becomes a short divider. */
export function SidebarSection({ label, collapsed, open = true, onToggle, action, icons, children }: {
  label: string
  collapsed: boolean
  open?: boolean
  /** The title folds the section. */
  onToggle?: () => void
  /** At the end of the title, on hover. */
  action?: React.ReactNode
  /** Stands in for the rows of a folded section. */
  icons?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-col gap-px [&:not(:has(a))]:hidden">
      {collapsed ? (
        <div aria-hidden="true" className="mx-auto my-[calc(var(--lh-gap)/2+2px)] h-px w-6 bg-white/[0.08]" />
      ) : (
        <div className="group/head mt-(--lh-gap) flex h-7 items-center pe-2">
          {onToggle ? (
            <button
              type="button"
              aria-expanded={open}
              onClick={onToggle}
              className={cn('flex h-6 min-w-0 flex-1 items-center gap-1.5 rounded-md ps-2.5 text-xs font-medium text-white/35 transition-colors hover:text-white/70', FOCUS_RING)}
            >
              <span className="truncate">{label}</span>
              <span className={cn('transition-opacity', open && 'opacity-0 group-focus-within/head:opacity-100 group-hover/head:opacity-100')}><Caret open={open} /></span>
            </button>
          ) : (
            <span aria-hidden="true" className="select-none truncate ps-2.5 text-xs font-medium text-white/35">{label}</span>
          )}
          {action && <span className="flex opacity-0 transition-opacity focus-within:opacity-100 group-hover/head:opacity-100">{action}</span>}
        </div>
      )}
      {open || collapsed ? children : <div className="flex flex-wrap gap-1 px-1 motion-safe:animate-in motion-safe:fade-in">{icons}</div>}
    </div>
  )
}

/** A page of a folded section. */
export function SidebarIconLink({ href, icon: Icon, label, active }: { href: string; icon: PhosphorIcon; label: string; active: boolean }) {
  return (
    <SidebarTooltip label={label} side="top">
      <Link
        href={href}
        prefetch
        aria-label={label}
        aria-current={active ? 'page' : undefined}
        className={cn('group/row relative flex size-[34px] items-center justify-center rounded-[10px] transition-colors', surface(active), FOCUS_RING)}
      >
        <RowPending />
        <Icon size={17} weight="fill" className={active ? 'text-white/90' : 'text-white/45 group-hover/row:text-white/75'} />
      </Link>
    </SidebarTooltip>
  )
}

/** A course's picture, or a quiet tile when it has none. */
export function CourseThumb({ src, name }: { src?: string; name: string }) {
  const [failed, setFailed] = React.useState<string | null>(null)
  if (src && failed !== src) {
    return <img src={src} alt="" loading="lazy" onError={() => setFailed(src)} className="size-[18px] rounded-[5px] object-cover" />
  }
  return (
    <span aria-hidden="true" className="flex size-[18px] items-center justify-center rounded-[5px] bg-white/[0.1] text-[10px] font-semibold uppercase text-white/60">
      {Array.from(name.trim())[0] ?? ''}
    </span>
  )
}

// ── Which lists are open, remembered in this browser ─────────────────────

const NO_CHOICE: Record<string, boolean> = {}
const sections = createLocalStore<Record<string, boolean>>(
  (raw) => (raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Record<string, boolean>) : NO_CHOICE),
  NO_CHOICE,
)
const SECTIONS_KEY = 'dash-menu-sections'

/** Open or closed as last left; `fallback` until the member chooses. */
export function useSidebarOpen(id: string, fallback: boolean): [boolean, () => void] {
  const stored = useLocalStore(sections, SECTIONS_KEY)
  const open = stored[id] ?? fallback
  return [open, () => sections.set(SECTIONS_KEY, { ...sections.get(SECTIONS_KEY), [id]: !open })]
}
