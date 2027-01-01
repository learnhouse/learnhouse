'use client'

import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import LanguageDetector from 'i18next-browser-languagedetector';
// English is split in two at build time (scripts/split-en-locale.js, run from
// next.config.js): the strings public and learner pages can render ship with
// every page, the admin-only ones load when the dashboard, editor or
// backoffice opens (loadAdminStrings below).
import enCore from '../locales/generated/en.core.json';
import { EDITION_LOCALES } from '@ee/locales';
import { canonicalTag, loadDateLocale } from './format';

const LOCALE_LOADERS: Record<string, () => Promise<{ default: any }>> = {
  fr: () => import('../locales/fr.json'),
  de: () => import('../locales/de.json'),
  es: () => import('../locales/es.json'),
  ar: () => import('../locales/ar.json'),
  ja: () => import('../locales/ja.json'),
  pt: () => import('../locales/pt.json'),
  ru: () => import('../locales/ru.json'),
  zh: () => import('../locales/zh.json'),
  hi: () => import('../locales/hi.json'),
  ko: () => import('../locales/ko.json'),
  it: () => import('../locales/it.json'),
  tr: () => import('../locales/tr.json'),
  vi: () => import('../locales/vi.json'),
  id: () => import('../locales/id.json'),
  pl: () => import('../locales/pl.json'),
  uk: () => import('../locales/uk.json'),
  nl: () => import('../locales/nl.json'),
  th: () => import('../locales/th.json'),
  bn: () => import('../locales/bn.json'),
  fa: () => import('../locales/fa.json'),
  sk: () => import('../locales/sk.json'),
  sv: () => import('../locales/sv.json'),
  da: () => import('../locales/da.json'),
  fi: () => import('../locales/fi.json'),
  ca: () => import('../locales/ca.json'),
};

// The server keeps every English string: it renders the admin areas too, and
// nothing it loads reaches the browser. Next compiles `typeof window` to a
// constant per bundle, so this require is dropped from client code.
const enStrings: Record<string, unknown> =
  typeof window === 'undefined'
    ? require('../locales/generated/en.full.json')
    : enCore

// Only bundle English; lazy-load all other locales on demand
const resources = {
  en: { common: enStrings },
};

// The server always renders English (it can't read the visitor's
// localStorage pick). If a locale bundle lands before React hydrates, the first
// client render is in that language and hydration fails (React #418), which
// throws away the server HTML. So bundles that arrive before hydration wait
// here until I18nProvider has mounted (markHydrated) and the browser is idle:
// Suspense boundaries hydrate in later tasks than the root, and idle time is
// the first point where all of that work is done.
let hydrated = typeof window === 'undefined'
let releaseScheduled = false
let pendingBundles: Array<() => void> = []

function releasePendingBundles() {
  hydrated = true
  const run = pendingBundles
  pendingBundles = []
  run.forEach((add) => add())
}

export function markHydrated() {
  if (hydrated || releaseScheduled) return
  releaseScheduled = true
  const idle = (window as any).requestIdleCallback as
    | ((cb: () => void, opts?: { timeout: number }) => number)
    | undefined
  if (idle) idle(releasePendingBundles, { timeout: 1500 })
  else window.setTimeout(releasePendingBundles, 300)
}

// Every bundle goes through here, so none can land mid-hydration.
function queueBundle(code: string, data: Record<string, unknown>, onAdded?: () => void) {
  const add = () => i18n.addResourceBundle(code, 'common', data, true, true) && onAdded?.();
  if (hydrated) add();
  else pendingBundles.push(add);
}

async function loadLocale(lng: string) {
  const code = lng.split('-')[0]
  if (code === 'en' || !LOCALE_LOADERS[code]) return;
  if (i18n.hasResourceBundle(code, 'common')) return;

  try {
    const [mod, edition] = await Promise.all([
      LOCALE_LOADERS[code](),
      // The edition's own strings are an extra: without them the rest still loads.
      EDITION_LOCALES[code]?.().catch((e) => {
        console.warn(`Failed to load edition strings: ${lng}`, e);
        return null;
      }),
    ]);
    queueBundle(code, mod.default);
    if (edition) queueBundle(code, edition.default);
  } catch (e) {
    console.warn(`Failed to load locale: ${lng}`, e);
  }
}

// ---------------------------------------------------------------------------
// Admin-only English strings
// ---------------------------------------------------------------------------
// A promise React's use() can read without suspending: the server already
// holds every string, and so does the browser once the admin file is in.
type Thenable = Promise<void> & { status?: 'fulfilled'; value?: undefined }
function fulfilled(): Thenable {
  const p = Promise.resolve() as Thenable
  p.status = 'fulfilled'
  p.value = undefined
  return p
}

let adminStrings: Thenable | null = typeof window === 'undefined' ? fulfilled() : null
let adminStringsLoaded = typeof window === 'undefined'

/**
 * Load the admin-only English strings. Returns the same promise on every call,
 * so AdminStrings can hand it to use(). Never rejects: if the file can't be
 * fetched the admin areas still render (with keys for the missing labels) and
 * the next call tries again.
 */
export function loadAdminStrings(): Promise<void> {
  if (adminStrings) return adminStrings
  const pending: Thenable = import('../locales/generated/en.admin.json')
    .then(
      (mod) =>
        new Promise<void>((resolve) =>
          queueBundle('en', mod.default as Record<string, unknown>, () => {
            adminStringsLoaded = true
            pending.status = 'fulfilled'
            pending.value = undefined
            resolve()
          }),
        ),
    )
    .catch((e) => {
      console.warn('Failed to load admin strings', e)
      adminStrings = null
    })
  adminStrings = pending
  return pending
}

export function adminStringsReady(): boolean {
  return adminStringsLoaded
}

// A sandboxed iframe without allow-same-origin throws on any document.cookie
// access, and the detector's cookie lookup doesn't catch it: i18n init failed
// and embedded pages rendered nothing. Leave cookies out when they can't be read.
function cookiesReadable(): boolean {
  if (typeof document === 'undefined') return true
  try {
    void document.cookie
    return true
  } catch {
    return false
  }
}
const canUseCookies = cookiesReadable()

i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    resources,
    fallbackLng: 'en',
    ns: ['common'],
    defaultNS: 'common',
    interpolation: {
      escapeValue: false, // react already safes from xss
    },
    // A key the browser doesn't have may be an admin-only string rendered
    // outside the admin areas. Fetch the admin file (the consumer re-renders
    // when it lands, via bindI18nStore) and answer exactly as i18next would
    // otherwise: the default value, or the key.
    parseMissingKeyHandler: (key: string, defaultValue?: unknown) => {
      if (!adminStringsLoaded) void loadAdminStrings()
      return (defaultValue ?? key) as string
    },
    detection: {
      order: canUseCookies
        ? ['localStorage', 'cookie', 'querystring', 'navigator', 'path', 'subdomain']
        : ['localStorage', 'querystring', 'navigator', 'path', 'subdomain'],
      caches: canUseCookies ? ['localStorage', 'cookie'] : ['localStorage'],
      lookupLocalStorage: 'i18nextLng',
      lookupCookie: 'i18next',
      // Discard bad candidates so detection can continue to the next source.
      convertDetectedLanguage: (lng) => canonicalTag(lng, ''),
    },
    react: {
      useSuspense: false,
      // Non-English bundles arrive after the first render (see loadLocale).
      // Adding a bundle doesn't change the language, so without this the `t`
      // from useTranslation keeps its identity and anything memoized on it
      // (useMemo(..., [t])) stays in English until a full reload. Re-rendering
      // on the store's 'added' event hands every consumer a fresh `t`.
      bindI18nStore: 'added',
    }
  });

// Load the detected language if it's not English. Rendering doesn't wait for
// it: English shows first and useTranslation consumers re-render when the
// bundle is added (bindI18nStore above). The promise is exported for callers
// that need the translations in place before acting.
// The date locale rides along: dayjs keeps its own registry, and without this
// every "2 hours ago" renders in English no matter the language.
export const initialLocaleReady = Promise.all([
  loadLocale(i18n.language.split('-')[0]),
  loadDateLocale(i18n.language),
]).then(() => undefined);

/**
 * Switch language safely: preloads the bundle before switching
 * so the UI never flashes English as a fallback.
 */
/** Every UI language the app ships. */
export const SUPPORTED_LANGUAGES = ['en', ...Object.keys(LOCALE_LOADERS)]

export async function changeLanguage(lng: string) {
  const locale = canonicalTag(lng)
  await Promise.all([loadLocale(locale), loadDateLocale(locale)])
  return i18n.changeLanguage(locale)
}

export default i18n;
