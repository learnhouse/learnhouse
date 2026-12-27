'use client'
import React from 'react'
import { MagnifyingGlass } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import { SidebarIconButton, SidebarTooltip, type TooltipSide } from '@components/Dashboard/Menus/sidebarKit'
import { useCommandPalette } from './CommandPaletteContext'
import { useIsMac } from '@/hooks/useIsMac'

/** Opens the command palette, from the sidebar's header. */
export default function CommandPaletteTrigger({ side = 'bottom', className }: { side?: TooltipSide | 'bottom'; className?: string }) {
  const { t } = useTranslation()
  const { setOpen } = useCommandPalette()
  const isMac = useIsMac()
  const label = t('dashboard.search.trigger')
  return (
    <SidebarTooltip side={side} label={<>{label} <kbd className="ms-1 font-sans text-white/45">{isMac ? '⌘K' : 'Ctrl K'}</kbd></>}>
      <SidebarIconButton size="md" label={label} onClick={() => setOpen(true)} className={className}>
        <MagnifyingGlass size={17} weight="regular" />
      </SidebarIconButton>
    </SidebarTooltip>
  )
}
