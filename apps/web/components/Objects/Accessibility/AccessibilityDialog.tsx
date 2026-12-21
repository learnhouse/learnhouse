'use client'

import React from 'react'
import * as DialogPrimitive from '@radix-ui/react-dialog'
import { useTranslation } from 'react-i18next'
import { X } from '@phosphor-icons/react'
import AccessibilitySettings from './AccessibilitySettings'

/**
 Accessible mode's settings over any page: opened by the skip link, the
 header button, the user menu and both command palettes. Changes apply as
 they are made, so the page behind is the live preview.
*/
export default function AccessibilityDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (_open: boolean) => void
}) {
  const { t } = useTranslation()
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay
          className="fixed inset-0 bg-black/30 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=open]:fade-in-0 data-[state=closed]:fade-out-0"
          style={{ zIndex: 'var(--z-modal-backdrop)' as any }}
        />
        <DialogPrimitive.Content
          data-testid="a11y-dialog"
          className="fixed inset-x-3 top-[4vh] mx-auto flex max-h-[92vh] w-auto max-w-[640px] flex-col overflow-hidden rounded-2xl bg-[#f8f8f8] shadow-2xl shadow-black/15 ring-1 ring-black/5 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=open]:fade-in-0 data-[state=closed]:fade-out-0 data-[state=open]:zoom-in-95 data-[state=closed]:zoom-out-95 sm:top-[6vh]"
          style={{ zIndex: 'var(--z-modal)' as any }}
        >
          <div className="flex items-start justify-between gap-4 border-b border-black/5 bg-white px-5 py-4">
            <div className="min-w-0">
              <DialogPrimitive.Title className="text-base font-semibold text-neutral-900">
                {t('accessibility.title')}
              </DialogPrimitive.Title>
              <DialogPrimitive.Description className="mt-0.5 text-sm text-neutral-500">
                {t('accessibility.dialog_subtitle')}
              </DialogPrimitive.Description>
            </div>
            <DialogPrimitive.Close
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-neutral-500 transition-colors hover:bg-neutral-100 hover:text-neutral-800"
              aria-label={t('common.close')}
            >
              <X size={18} weight="bold" />
            </DialogPrimitive.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-5" style={{ scrollbarWidth: 'thin' }}>
            <AccessibilitySettings compact />
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
