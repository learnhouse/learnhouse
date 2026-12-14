'use client'

import React from 'react'
import { useTranslation } from 'react-i18next'
import { usePathname } from 'next/navigation'
import { useAccessibility } from '@components/Contexts/AccessibilityContext'
import { isA11yExempt } from '@/lib/a11y/preferences'

/** The page content: the shell's main landmark (id main-content), else any main, else the first heading. */
export function findMainContent(doc: Document = document): HTMLElement | null {
  return (
    doc.getElementById('main-content') ??
    doc.querySelector<HTMLElement>('main') ??
    doc.querySelector<HTMLElement>('h1')
  )
}

/** Moves focus to an element that may not be focusable on its own, and brings it into view. */
export function focusElement(el: HTMLElement) {
  if (!el.hasAttribute('tabindex') && !el.matches('a[href], button, input, select, textarea')) {
    el.setAttribute('tabindex', '-1')
  }
  el.focus({ preventScroll: true })
  el.scrollIntoView({ block: 'start' })
}

/**
 The first two Tab stops on every page, hidden until focused (WCAG 2.4.1):
 skip past the menus to the content, and open the accessibility settings, so
 a keyboard or screen reader user can turn on accessible mode before reaching
 anything else.
*/
export default function SkipLinks() {
  const { t } = useTranslation()
  const { openSettings } = useAccessibility()
  const pathname = usePathname()

  const skip = (e: React.MouseEvent<HTMLAnchorElement>) => {
    // Handled here rather than by the hash: no #fragment left in the URL, and
    // pages without the id still get somewhere useful.
    e.preventDefault()
    const target = findMainContent()
    if (target) focusElement(target)
  }

  // Embeds live inside someone else's page, which owns the skip links (and
  // accessible mode does not apply there).
  if (pathname && isA11yExempt(pathname)) return null

  return (
    <nav className="lh-skip-links" aria-label={t('accessibility.skip_links_label')}>
      <a href="#main-content" onClick={skip} className="lh-skip-link" data-testid="skip-to-content">
        {t('accessibility.skip_to_content')}
      </a>
      <button type="button" onClick={openSettings} className="lh-skip-link" data-testid="skip-to-accessibility">
        {t('accessibility.open_settings')}
      </button>
    </nav>
  )
}
