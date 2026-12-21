import '../styles/globals.css'
import React from 'react'
import type { Metadata, Viewport } from 'next'
import Providers from '@components/Providers'
import ImageFallbackGuard from '@components/Utils/ImageFallbackGuard'
import { Wix_Madefor_Text, Tajawal, Atkinson_Hyperlegible, Lexend } from 'next/font/google'
import { getInstanceMode } from '@lib/saas'
import { setServerDeploymentMode } from '@services/config/config'
import { a11yInitScript, dirInitScript, embedBgScript, runtimeConfigScript, themeInitScript, translateGuardScript } from '@/lib/headScripts'
import SkipLinks from '@components/Objects/Accessibility/SkipLinks'

// A blocking head script, inline when its source could be read, else the
// original synchronous tag.
function HeadScript({ file, text }: { file: string; text: string | null }) {
  if (text === null) {
    // eslint-disable-next-line @next/next/no-sync-scripts
    return <script src={file} />
  }
  return <script dangerouslySetInnerHTML={{ __html: text }} />
}

const wixMadeforText = Wix_Madefor_Text({
  subsets: ['latin'],
  display: 'swap',
  variable: '--font-default',
})

// Wix Madefor Text has no Arabic subset, so Arabic would otherwise fall back to
// whatever the OS provides (Geeza Pro, Segoe UI, Noto) and look like a
// different product on every platform.
//
// Tajawal is the Arabic face for the whole product. It is FORCED whenever the
// UI is Arabic (see globals.css), not merely offered as a fallback: Tajawal
// ships a Latin subset too, so a mixed Arabic screen renders in one typeface
// instead of switching per glyph between two designs with different
// proportions.
//
// Weights are 200-900 with no 600, so a `font-semibold` element rounds up to 700,
// which is the intended reading.
const tajawal = Tajawal({
  subsets: ['arabic', 'latin'],
  weight: ['300', '400', '500', '700', '800'],
  display: 'swap',
  variable: '--font-arabic',
  // Only RTL/Arabic screens use it, so don't make every visitor download it.
  preload: false,
})

// Accessible mode's reading faces (lib/a11y/preferences.ts `font`). Only a
// reader who picks one downloads it: nothing is preloaded, and the browser
// fetches a face only once a rule uses it (styles/accessibility.css).
// Atkinson Hyperlegible was drawn for low-vision readers (Braille Institute):
// letters that are easy to tell apart (Il1, 0O). Lexend widens letter shapes
// and spacing for reading fluency, which many dyslexic readers prefer.
// Regular and bold only: a semibold label renders bold, which is the
// clearer reading for this face anyway.
const a11yLegible = Atkinson_Hyperlegible({
  subsets: ['latin', 'latin-ext'],
  weight: ['400', '700'],
  style: ['normal', 'italic'],
  display: 'swap',
  variable: '--font-a11y-legible',
  preload: false,
})
const a11yReading = Lexend({
  subsets: ['latin', 'latin-ext'],
  display: 'swap',
  variable: '--font-a11y-reading',
  preload: false,
})

// viewport-fit=cover lets the phone shell paint under the notch and home
// indicator; the bars pad themselves with env(safe-area-inset-*). Pinch zoom
// stays enabled: inputs are 16px on phones so focusing one never auto-zooms.
export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
  themeColor: '#ffffff',
}

// Saved to the home screen, the app opens without browser chrome.
export const metadata: Metadata = {
  appleWebApp: { capable: true, statusBarStyle: 'default' },
  formatDetection: { telephone: false },
  generator: 'LearnHouse',
}

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  // Resolve the deployment mode once (cached for a minute) and use it on both
  // sides: server renders read it via setServerDeploymentMode, the browser via
  // data-lh-mode below (the LH_mode cookie can be blocked, e.g. Safari private
  // mode), so mode- and plan-dependent markup hydrates cleanly.
  const deploymentMode = await getInstanceMode()
  setServerDeploymentMode(deploymentMode)
  // `dir` is deliberately absent from the <html> below. React only reconciles
  // attributes present in its virtual tree, so leaving it out means React never
  // clobbers what dir-init.js wrote before paint. `lang="en"` stays as the
  // no-JS baseline for crawlers; the script overwrites it for everyone else.
  return (
    <html
      className={`${wixMadeforText.variable} ${tajawal.variable} ${a11yLegible.variable} ${a11yReading.variable}`}
      lang="en"
      data-lh-mode={deploymentMode}
      suppressHydrationWarning
    >
      <head>
        {/* Run before the body paints and before hydration, in this order:
            dir-init sets <html lang/dir> so an RTL locale never flashes LTR;
            theme-init sets <html data-theme="dark"> for a user who picked
            dark (manual only, never the OS), so dark never flashes white;
            a11y-init sets the accessible mode attributes (text size,
            contrast, focus, motion…) so the page never jumps after paint;
            runtime-config must define window.__RUNTIME_CONFIG__ before any
            app JS; embed-bg paints embed routes dark before first paint;
            translate-guard keeps browser page translation from crashing React.
            Inlined (see lib/headScripts.ts): as separate <script src> they were
            blocking round trips each before the first paint. A file that can't be
            read falls back to the old synchronous tag, same order. */}
        <HeadScript file="/dir-init.js" text={dirInitScript()} />
        <HeadScript file="/theme-init.js" text={themeInitScript()} />
        <HeadScript file="/a11y-init.js" text={a11yInitScript()} />
        <HeadScript file="/runtime-config.js" text={runtimeConfigScript()} />
        <HeadScript file="/embed-bg.js" text={embedBgScript()} />
        <HeadScript file="/translate-guard.js" text={translateGuardScript()} />
      </head>
      <body suppressHydrationWarning>
        <Providers>
          {/* The first Tab stop on every page: skip to the content, open the
              accessibility settings. */}
          <SkipLinks />
          <ImageFallbackGuard />
          {/* No fade-in from opacity 0 here: Chrome does not count content
              painted at opacity 0 as contentful, and a compositor-only fade
              never re-reports it, so every page's FCP/LCP waited for the next
              React render (on the sign-in link pages, the redirect: 5-10 s).
              No main landmark here: each shell wraps the page content in its
              own (MainContent, id main-content) after its navigation, so the
              landmark and the skip link land past the menus, and never nest. */}
          <div id="lh-app">
            {children}
          </div>
        </Providers>
      </body>
    </html>
  )
}
