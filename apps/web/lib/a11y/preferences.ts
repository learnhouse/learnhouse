/*
 Accessible mode: the reader's own display and input adjustments.

 One switch (`enabled`) turns the whole mode on or off. While it is on, the
 individual settings below apply; while it is off, the app looks and behaves
 exactly as it always did, but the settings are kept, so turning the mode back
 on restores the reader's own setup. The first time the mode is turned on it
 starts from RECOMMENDED_A11Y_PREFS.

 How it is applied
   <html data-a11y …>        set before first paint by public/a11y-init.js
                             (inlined in the root layout), and by
                             applyA11yPrefs() when the reader changes a setting.
                             One attribute per CSS-driven setting, see
                             a11yAttributes().
   styles/accessibility.css  everything keyed off those attributes.
   JS readers                shortcuts (single-key off), the video player
                             (captions on, no autoplay), the reading guide and
                             motion read readA11yPrefs() / useA11yPrefs().

 Where it is kept
   localStorage `lh:a11y`    this browser, read before paint (no flash).
   user.ui_preferences.accessibility
                             the account, so a signed-in reader gets the same
                             setup on every browser (AccessibilityProvider).

 Keep A11Y_STORAGE_KEY, the attribute names and the exempt routes in sync with
 public/a11y-init.js, which runs before any bundle and cannot import this
 (tests/accessibility.test.mjs checks both).
*/

export type TextScale = 100 | 112 | 125 | 150
export type A11yFont = 'default' | 'legible' | 'reading'

export interface A11yPrefs {
  /** The mode itself. Off: nothing below applies. */
  enabled: boolean
  /** Text and interface size, in percent of the normal size. */
  textScale: TextScale
  /** Darker secondary text, visible borders, no faint greys. */
  highContrast: boolean
  /** No animations, transitions or smooth scrolling (also on whenever the OS asks for it). */
  reduceMotion: boolean
  /** A thick two-tone focus ring on whatever has keyboard focus. */
  strongFocus: boolean
  /** Atkinson Hyperlegible (low vision) or Lexend (reading fluency) everywhere. */
  font: A11yFont
  /** WCAG 1.4.12 text spacing: taller lines, wider letters and words. */
  textSpacing: boolean
  /** Links underlined, so they never rely on color alone. */
  underlineLinks: boolean
  /** Buttons, tabs and checkboxes get a bigger hit area. */
  largeTargets: boolean
  /** A larger mouse pointer. */
  largeCursor: boolean
  /** A reading ruler that follows the pointer and dims the rest of the page. */
  readingGuide: boolean
  /** Single-character shortcuts (j, k, g c, ?) off, for speech input and switch users. */
  disableSingleKeyShortcuts: boolean
  /** Video captions shown and transcripts open by default. */
  captions: boolean
  /** Videos never start by themselves. */
  stopAutoplay: boolean
}

export const A11Y_STORAGE_KEY = 'lh:a11y'
/** Fired on window after the preferences change in this tab. */
export const A11Y_CHANGE_EVENT = 'lh:a11y-change'

export const TEXT_SCALES: readonly TextScale[] = [100, 112, 125, 150]
export const A11Y_FONTS: readonly A11yFont[] = ['default', 'legible', 'reading']

/** Everything off: the app as it always was. */
export const DEFAULT_A11Y_PREFS: Readonly<A11yPrefs> = Object.freeze({
  enabled: false,
  textScale: 100,
  highContrast: false,
  reduceMotion: false,
  strongFocus: false,
  font: 'default',
  textSpacing: false,
  underlineLinks: false,
  largeTargets: false,
  largeCursor: false,
  readingGuide: false,
  disableSingleKeyShortcuts: false,
  captions: false,
  stopAutoplay: false,
})

/**
 Where the mode starts the first time it is turned on: the adjustments that
 help most people and cost nothing in layout. Single-key shortcuts stay on
 (keyboard users rely on them); the reader can turn them off.
*/
export const RECOMMENDED_A11Y_PREFS: Readonly<A11yPrefs> = Object.freeze({
  ...DEFAULT_A11Y_PREFS,
  enabled: true,
  textScale: 112,
  highContrast: true,
  reduceMotion: true,
  strongFocus: true,
  underlineLinks: true,
  largeTargets: true,
  captions: true,
  stopAutoplay: true,
})

const BOOLEAN_KEYS = [
  'enabled',
  'highContrast',
  'reduceMotion',
  'strongFocus',
  'textSpacing',
  'underlineLinks',
  'largeTargets',
  'largeCursor',
  'readingGuide',
  'disableSingleKeyShortcuts',
  'captions',
  'stopAutoplay',
] as const satisfies readonly (keyof A11yPrefs)[]

export function isTextScale(value: unknown): value is TextScale {
  return typeof value === 'number' && (TEXT_SCALES as readonly number[]).includes(value)
}

export function isA11yFont(value: unknown): value is A11yFont {
  return typeof value === 'string' && (A11Y_FONTS as readonly string[]).includes(value)
}

/**
 The preferences in an untrusted blob (localStorage, the session, an old
 client): every known field that has a valid value is kept, anything else
 reads as its default. Never throws.
*/
export function parseA11yPrefs(raw: unknown): A11yPrefs {
  const out: A11yPrefs = { ...DEFAULT_A11Y_PREFS }
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out
  const src = raw as Record<string, unknown>
  for (const key of BOOLEAN_KEYS) {
    if (typeof src[key] === 'boolean') out[key] = src[key] as boolean
  }
  if (isTextScale(src.textScale)) out.textScale = src.textScale
  if (isA11yFont(src.font)) out.font = src.font
  return out
}

/** True when the blob would change nothing (no need to store it). */
export function isDefaultA11yPrefs(prefs: A11yPrefs): boolean {
  return (Object.keys(DEFAULT_A11Y_PREFS) as (keyof A11yPrefs)[]).every((k) => prefs[k] === DEFAULT_A11Y_PREFS[k])
}

export function sameA11yPrefs(a: A11yPrefs, b: A11yPrefs): boolean {
  return (Object.keys(DEFAULT_A11Y_PREFS) as (keyof A11yPrefs)[]).every((k) => a[k] === b[k])
}

/** True when at least one adjustment differs from the standard look. */
export function hasAdjustments(prefs: A11yPrefs): boolean {
  return (Object.keys(DEFAULT_A11Y_PREFS) as (keyof A11yPrefs)[]).some(
    (k) => k !== 'enabled' && prefs[k] !== DEFAULT_A11Y_PREFS[k],
  )
}

/**
 Turning the mode on: the reader's own setup if they have one, else the
 recommended set. Turning it off keeps the setup for next time.
*/
export function withEnabled(prefs: A11yPrefs, enabled: boolean): A11yPrefs {
  if (!enabled) return { ...prefs, enabled: false }
  if (hasAdjustments(prefs)) return { ...prefs, enabled: true }
  return { ...RECOMMENDED_A11Y_PREFS }
}

/** What applies right now: the settings while the mode is on, the defaults otherwise. */
export function effectiveA11yPrefs(prefs: A11yPrefs): A11yPrefs {
  return prefs.enabled ? prefs : { ...DEFAULT_A11Y_PREFS }
}

/**
 The <html> attributes for the CSS-driven settings (null = attribute absent).
 public/a11y-init.js writes the same attributes from the same rules.
*/
export function a11yAttributes(prefs: A11yPrefs): Record<string, string | null> {
  const p = effectiveA11yPrefs(prefs)
  return {
    'data-a11y': p.enabled ? '' : null,
    'data-a11y-text': p.enabled && p.textScale !== 100 ? String(p.textScale) : null,
    'data-a11y-contrast': p.highContrast ? 'high' : null,
    'data-a11y-motion': p.reduceMotion ? 'reduce' : null,
    'data-a11y-focus': p.strongFocus ? 'strong' : null,
    'data-a11y-font': p.enabled && p.font !== 'default' ? p.font : null,
    'data-a11y-spacing': p.textSpacing ? 'wide' : null,
    'data-a11y-links': p.underlineLinks ? 'underline' : null,
    'data-a11y-targets': p.largeTargets ? 'large' : null,
    'data-a11y-cursor': p.largeCursor ? 'large' : null,
  }
}

/** Routes that never take the reader's adjustments: embeds live in someone else's page. */
export function isA11yExempt(pathname: string): boolean {
  return /^\/embed\//.test(pathname)
}

// ── the store (one per tab) ────────────────────────────────────────────────

let current: A11yPrefs | null = null

export function readStoredA11yPrefs(): A11yPrefs {
  try {
    const raw = window.localStorage.getItem(A11Y_STORAGE_KEY)
    return raw ? parseA11yPrefs(JSON.parse(raw)) : { ...DEFAULT_A11Y_PREFS }
  } catch {
    return { ...DEFAULT_A11Y_PREFS }
  }
}

export function storeA11yPrefs(prefs: A11yPrefs): void {
  try {
    if (isDefaultA11yPrefs(prefs)) window.localStorage.removeItem(A11Y_STORAGE_KEY)
    else window.localStorage.setItem(A11Y_STORAGE_KEY, JSON.stringify(prefs))
  } catch {
    // storage blocked (private mode): the choice lasts for this page only
  }
}

/** The preferences this tab is using (stored ones until something changes them). */
export function readA11yPrefs(): A11yPrefs {
  if (typeof window === 'undefined') return DEFAULT_A11Y_PREFS
  if (!current) current = readStoredA11yPrefs()
  return current
}

/** Paints `prefs` on <html> and tells listeners. Attributes are skipped on exempt routes. */
export function applyA11yPrefs(prefs: A11yPrefs): void {
  if (typeof document === 'undefined') return
  current = prefs
  if (!isA11yExempt(window.location.pathname)) {
    const root = document.documentElement
    for (const [name, value] of Object.entries(a11yAttributes(prefs))) {
      if (value === null) root.removeAttribute(name)
      else root.setAttribute(name, value)
    }
  }
  window.dispatchEvent(new CustomEvent(A11Y_CHANGE_EVENT, { detail: prefs }))
}

/** For non-React code: is the given adjustment active right now? */
export function a11yActive<K extends keyof A11yPrefs>(key: K): A11yPrefs[K] {
  return effectiveA11yPrefs(readA11yPrefs())[key]
}

/** True when the reader asked for less motion, here or in the OS. */
export function prefersReducedMotion(): boolean {
  if (a11yActive('reduceMotion')) return true
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}
