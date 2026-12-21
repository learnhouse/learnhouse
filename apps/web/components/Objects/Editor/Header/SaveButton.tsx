'use client'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { FloppyDisk } from '@phosphor-icons/react'
import { HBTN, HEADER_ICON, HLABEL } from './headerStyles'

/** Saves by hand (⌘S), when live editing is off. */
export default function SaveButton({ dirty, onSave }: { dirty: boolean; onSave: () => void }) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      onClick={onSave}
      data-testid="manual-save"
      title={t('editor.save_shortcut', 'Save (⌘S)')}
      aria-label={t('editor.save', 'Save')}
      className={
        dirty
          ? 'inline-flex h-8 min-w-8 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-2 sm:px-2.5 text-[13px] font-semibold text-white shadow-[0_1px_1px_rgba(0,0,0,0.08),0_0_0_1px_rgba(2,132,199,0.9)] transition-colors hover:bg-sky-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-600/30'
          : HBTN
      }
    >
      <FloppyDisk size={HEADER_ICON} />
      <span className={HLABEL}>{t('editor.save', 'Save')}</span>
      <kbd className={`hidden rounded px-1 font-sans text-[11px] lg:inline ${dirty ? 'bg-white/20' : 'bg-neutral-100 text-neutral-500'}`}>⌘S</kbd>
    </button>
  )
}
