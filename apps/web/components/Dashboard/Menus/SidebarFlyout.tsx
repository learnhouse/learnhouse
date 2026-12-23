'use client'
import React from 'react'
import Link from 'next/link'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { HoverMenuContent, HoverMenuItem, HoverMenuLabel } from '@components/ui/hover-menu'
import { MENU_ITEM_CLASS } from './sidebarKit'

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
