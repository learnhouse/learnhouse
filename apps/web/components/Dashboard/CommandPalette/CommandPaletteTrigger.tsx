'use client'
import React from 'react'
import { MagnifyingGlass } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import { useCommandPalette } from './CommandPaletteContext'
import { useIsMac } from '@/hooks/useIsMac'

interface Props {
  isCollapsed?: boolean
}

export default function CommandPaletteTrigger({ isCollapsed = false }: Props) {
  const { t } = useTranslation()
  const { setOpen } = useCommandPalette()
  const isMac = useIsMac()

  if (isCollapsed) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t('dashboard.search.trigger')}
        className="flex h-8 w-full items-center justify-center rounded-lg text-white/45 transition-colors hover:bg-white/[0.06] hover:text-white"
      >
        <MagnifyingGlass size={18} />
      </button>
    )
  }

  return (
    <button
      type="button"
      onClick={() => setOpen(true)}
      aria-keyshortcuts={isMac ? 'Meta+K' : 'Control+K'}
      className="group flex h-8 w-full items-center gap-2 rounded-lg bg-white/[0.04] px-2.5 text-start transition-colors hover:bg-white/[0.07]"
    >
      <MagnifyingGlass aria-hidden="true" size={14} className="shrink-0 text-white/35 group-hover:text-white/60" />
      <span className="flex-1 text-[12.5px] font-normal text-white/40 group-hover:text-white/60">
        {t('dashboard.search.trigger')}
      </span>
      <kbd aria-hidden="true" className="hidden sm:inline-flex shrink-0 h-[18px] items-center rounded bg-white/[0.08] px-1.5 font-sans text-[10.5px] font-medium leading-none tracking-wide text-white/50 group-hover:bg-white/10 group-hover:text-white/75">
        {isMac ? '⌘K' : 'Ctrl K'}
      </kbd>
    </button>
  )
}
