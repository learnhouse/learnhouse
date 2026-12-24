/**
 * Locale-aware date and number formatting in one place, so a locale change
 * reaches every date on screen.
 *
 * Before this existed, all 12 dayjs call sites extended `relativeTime` locally
 * and none imported a `dayjs/locale/*`, so "2 hours ago" rendered in English
 * in all 22 languages.
 */

import dayjs from 'dayjs'
import relativeTime from 'dayjs/plugin/relativeTime'
import { baseCode } from './direction'

dayjs.extend(relativeTime)

/** Mirrors LOCALE_LOADERS in lib/i18n.ts. English is dayjs's built-in default. */
const DAYJS_LOCALES: Record<string, () => Promise<unknown>> = {
  ar: () => import('dayjs/locale/ar'),
  bn: () => import('dayjs/locale/bn'),
  de: () => import('dayjs/locale/de'),
  es: () => import('dayjs/locale/es'),
  fa: () => import('dayjs/locale/fa'),
  fr: () => import('dayjs/locale/fr'),
  hi: () => import('dayjs/locale/hi'),
  id: () => import('dayjs/locale/id'),
  it: () => import('dayjs/locale/it'),
  ja: () => import('dayjs/locale/ja'),
  ko: () => import('dayjs/locale/ko'),
  nl: () => import('dayjs/locale/nl'),
  pl: () => import('dayjs/locale/pl'),
  pt: () => import('dayjs/locale/pt'),
  ru: () => import('dayjs/locale/ru'),
  sk: () => import('dayjs/locale/sk'),
  th: () => import('dayjs/locale/th'),
  tr: () => import('dayjs/locale/tr'),
  uk: () => import('dayjs/locale/uk'),
  vi: () => import('dayjs/locale/vi'),
  zh: () => import('dayjs/locale/zh'),
}

const INTL_LOCALE_CACHE_MAX = 64
const intlLocaleCache = new Map<string, string>()

/**
 * NUMERALS: a deliberate product decision, kept behind one function.
 *
 * `Intl.NumberFormat('ar')` resolves to Eastern Arabic-Indic digits (٠١٢٣٤) on
 * most ICU builds, and `ar-SA` additionally defaults to the Hijri calendar.
 * Neither is right here: prices, seat counts and analytics sit next to
 * Latin-digit data coming straight from the API, and mixed numeral systems on
 * one screen read as broken rather than localised. Arabic-speaking regions are
 * also split (ar-EG and ar-SA use Arabic-Indic, ar-MA and ar-TN use Western),
 * so a bare `ar` has no single correct answer.
 *
 * So: Latin digits and the Gregorian calendar, everywhere. Month names and
 * relative times still localise. Flip this one function if an org asks for
 * native numerals.
 */
export function intlLocale(lng?: string): string {
  const key = lng ?? ''
  const cached = intlLocaleCache.get(key)
  if (cached) return cached
  const tag = canonicalTag(lng)
  const base = baseCode(tag)
  const locale = base === 'ar' || base === 'fa' ? `${base}-u-nu-latn` : tag
  // The input can come from a request cookie, so on the server it isn't a
  // small fixed set; keep the cache bounded.
  if (intlLocaleCache.size >= INTL_LOCALE_CACHE_MAX) intlLocaleCache.clear()
  intlLocaleCache.set(key, locale)
  return locale
}

/**
 * `Intl.*` throws a RangeError ("Incorrect locale information provided") on a
 * malformed tag, which took down whole pages. The language can come from a
 * cookie, localStorage or the browser, so expect `en_US`, empty strings and
 * outright junk; fall back to the base language, then English.
 */
export function canonicalTag(lng?: string, fallback = 'en'): string {
  const raw = String(lng || '').trim().replace(/_/g, '-')
  for (const candidate of [raw, raw.split('-')[0]]) {
    if (!candidate) continue
    try {
      const [tag] = Intl.getCanonicalLocales(candidate)
      if (tag) return tag
    } catch {
      // Malformed; try the next, shorter candidate.
    }
  }
  return fallback
}

/**
 * Load and activate the dayjs locale. Called from lib/i18n.ts on startup and on
 * every language change, so `dayjs.locale` is set before anything renders.
 */
export async function loadDateLocale(lng?: string): Promise<void> {
  const code = baseCode(lng)
  if (code === 'en') {
    dayjs.locale('en')
    return
  }
  const loader = DAYJS_LOCALES[code]
  if (!loader) return
  try {
    await loader()
    dayjs.locale(code)
  } catch (e) {
    console.warn(`Failed to load date locale: ${lng}`, e)
  }
}

const API_DATE_TIME = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(Z|[+-]\d{2}:?\d{2})?$/i

/**
 * Read a date from the API. Many are UTC without saying so
 * ("2026-12-24 10:00:00.123456"), and `new Date` takes those for the visitor's
 * local time. A zone in the value wins; anything that isn't a date-time (a bare
 * day, a number, a Date) parses as usual. Not for times a person picked, such
 * as assignment due dates.
 */
export function parseApiDate(value: string | number | Date): Date {
  const match = typeof value === 'string' ? API_DATE_TIME.exec(value.trim()) : null
  return match ? new Date(`${match[1]}T${match[2]}${match[3] || 'Z'}`) : new Date(value)
}

/**
 * Absolute date. Goes through Intl rather than dayjs on purpose: dayjs's `ar`
 * locale emits Arabic-Indic digits in its date formats, which is exactly what
 * intlLocale() is there to avoid.
 */
export function formatDate(
  value: string | number | Date,
  lng?: string,
  options?: Intl.DateTimeFormatOptions
): string {
  return new Intl.DateTimeFormat(intlLocale(lng), {
    dateStyle: 'medium',
    calendar: 'gregory',
    ...options,
  }).format(parseApiDate(value))
}

export function formatDateTime(
  value: string | number | Date,
  lng?: string,
  options?: Intl.DateTimeFormatOptions
): string {
  return formatDate(value, lng, { dateStyle: 'medium', timeStyle: 'short', ...options })
}

/** "2 hours ago". Words, not digits, which is why dayjs is fine here. */
export function formatRelative(value: string | number | Date, lng?: string): string {
  return dayjs(parseApiDate(value)).locale(baseCode(lng)).fromNow()
}

export function formatNumber(
  value: number,
  lng?: string,
  options?: Intl.NumberFormatOptions
): string {
  return new Intl.NumberFormat(intlLocale(lng), options).format(value)
}

export function formatCurrency(
  value: number,
  currency: string,
  lng?: string,
  options?: Intl.NumberFormatOptions
): string {
  return new Intl.NumberFormat(intlLocale(lng), {
    style: 'currency',
    currency,
    ...options,
  }).format(value)
}

export function formatPercent(
  value: number,
  lng?: string,
  options?: Intl.NumberFormatOptions
): string {
  return new Intl.NumberFormat(intlLocale(lng), {
    style: 'percent',
    maximumFractionDigits: 0,
    ...options,
  }).format(value)
}
