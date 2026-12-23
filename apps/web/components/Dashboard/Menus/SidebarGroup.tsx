'use client'
import React from 'react'
import Link from 'next/link'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { HoverMenu, HoverMenuContent, HoverMenuItem, HoverMenuLabel } from '@components/ui/hover-menu'
import { MENU_ITEM_CLASS, SidebarRow, SidebarSubList, SidebarSubRow, useSidebarOpen } from './sidebarKit'

/** A list in a flyout: a title and its links. */
export function SidebarFlyout({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <HoverMenuContent className="max-h-[70vh] w-60 overflow-y-auto rounded-xl">
      <HoverMenuLabel className="px-3.5 text-white/40">{label}</HoverMenuLabel>
      {children}
    </HoverMenuContent>
  )
}

export function SidebarFlyoutLink({ href, icon: Icon, leading, label, active, onClick }: {
  href: string
  icon?: PhosphorIcon
  leading?: React.ReactNode
  label: string
  active?: boolean
  onClick?: (_e: React.MouseEvent<HTMLElement>) => void
}) {
  return (
    <HoverMenuItem asChild>
      <Link href={href} prefetch={false} onClick={onClick} aria-current={active ? 'page' : undefined} className={cn(MENU_ITEM_CLASS, active && 'text-white')}>
        {leading ?? (Icon && <Icon size={16} weight="fill" className="shrink-0 text-white/50" />)}
        <span dir="auto" className="truncate">{label}</span>
      </Link>
    </HoverMenuItem>
  )
}

export interface SidebarEntry {
  key: string
  href: string
  label: string
  icon: PhosphorIcon
  active: boolean
  starred: boolean
  onStar: () => void
}

/**
 * Related pages behind one row. It opens in place and stays as left; closed,
 * or in the collapsed bar, the pages show in a flyout. Until the member
 * chooses, it is open while one of its pages is on screen.
 */
export default function SidebarGroup({ id, label, icon, entries, active, collapsed, navRef, onExpand, extraRows, extraLinks }: {
  id: string
  label: string
  icon: PhosphorIcon
  entries: SidebarEntry[]
  /** One of its pages is on screen. */
  active: boolean
  collapsed: boolean
  navRef: React.RefObject<HTMLElement | null>
  onExpand: () => void
  /** Rows an extension adds, for the open list and for the flyout. */
  extraRows?: React.ReactNode
  extraLinks?: React.ReactNode
}) {
  const [open, toggle] = useSidebarOpen(id, active)
  const listed = open && !collapsed
  return (
    <div>
      <HoverMenu
        anchorRef={navRef}
        content={
          listed ? null : (
            <SidebarFlyout label={label}>
              {entries.map((e) => <SidebarFlyoutLink key={e.key} href={e.href} icon={e.icon} label={e.label} active={e.active} />)}
              {extraLinks}
            </SidebarFlyout>
          )
        }
      >
        <SidebarRow
          icon={icon}
          label={label}
          collapsed={collapsed}
          hasMenu
          active={active && !listed}
          within={active}
          open={open}
          onToggle={() => {
            if (!collapsed) return toggle()
            onExpand()
            if (!open) toggle()
          }}
        />
      </HoverMenu>
      {!collapsed && (
        <SidebarSubList open={open} label={label}>
          {entries.map((e) => (
            <SidebarSubRow key={e.key} href={e.href} icon={e.icon} label={e.label} active={e.active} starred={e.starred} onStar={e.onStar} />
          ))}
          {extraRows}
        </SidebarSubList>
      )}
    </div>
  )
}
