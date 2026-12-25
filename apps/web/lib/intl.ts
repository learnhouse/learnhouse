/**
 * The part of date formatting that needs no date library, for components that
 * also ship outside the web app. Everything else goes through lib/format.
 */

import { baseCode } from './direction'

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
