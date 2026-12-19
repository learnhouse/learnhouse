'use client'

/*
 Ways into accessible mode from a header or menu. All of them open the same
 settings dialog through useAccessibility(); pick the one that fits the host:

   AccessibilityIconButton  the universal access button (public header, auth
                            pages), next to the theme button
   AccessibilityMenuItem    an item for Radix dropdown user menus
*/

import React from 'react'
import { useTranslation } from 'react-i18next'
import { PersonArmsSpread } from '@phosphor-icons/react'
import { useAccessibility } from '@components/Contexts/AccessibilityContext'
import { DropdownMenuItem } from '@components/ui/dropdown-menu'

const noopSubscribe = () => () => {}
function useMounted() {
  return React.useSyncExternalStore(noopSubscribe, () => true, () => false)
}

export function AccessibilityIconButton({ className = '', size = 16 }: { className?: string; size?: number }) {
  const { t } = useTranslation()
  const { prefs, openSettings } = useAccessibility()
  const on = useMounted() && prefs.enabled
  const label = on ? t('accessibility.button_label_on') : t('accessibility.button_label')
  return (
    <button
      type="button"
      onClick={openSettings}
      aria-label={label}
      title={label}
      aria-haspopup="dialog"
      data-testid="a11y-button"
      className={`relative inline-flex items-center justify-center rounded-lg outline-none transition-colors focus-visible:ring-2 focus-visible:ring-neutral-900/20 ${className}`}
    >
      <PersonArmsSpread size={size} weight={on ? 'fill' : 'bold'} />
      {on && (
        <span aria-hidden="true" className="absolute end-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-sky-500" />
      )}
    </button>
  )
}

export function AccessibilityMenuItem({ iconSize = 14 }: { iconSize?: number }) {
  const { t } = useTranslation()
  const { prefs, openSettings } = useAccessibility()
  return (
    <DropdownMenuItem
      // The menu closes first; opening the dialog on the next frame keeps
      // Radix from handing focus back to the (now gone) trigger.
      onSelect={() => requestAnimationFrame(openSettings)}
      className="flex items-center justify-between gap-3"
      data-testid="a11y-menu-item"
    >
      <span className="flex items-center gap-2 space-x-2">
        <PersonArmsSpread size={iconSize} weight={prefs.enabled ? 'fill' : 'regular'} />
        <span>{t('accessibility.title')}</span>
      </span>
      {prefs.enabled && (
        <span className="rounded-full bg-sky-50 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700">
          {t('accessibility.on_badge')}
        </span>
      )}
    </DropdownMenuItem>
  )
}
