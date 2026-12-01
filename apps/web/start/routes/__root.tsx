/// <reference types="vite/client" />
// The document shell, the Start counterpart of app/layout.tsx: same head
// scripts in the same order, same fonts (self-hosted), same Providers.

import type { ReactNode } from 'react'
import type { QueryClient } from '@tanstack/react-query'
import { createRootRouteWithContext, HeadContent, Outlet, Scripts, useRouter } from '@tanstack/react-router'
import { createServerFn } from '@tanstack/react-start'
import Providers from '@components/Providers'
import ImageFallbackGuard from '@components/Utils/ImageFallbackGuard'
import { getInstanceMode } from '@lib/saas'
import { setServerDeploymentMode } from '@services/config/config'
import type { StartTenant } from '../lib/paths'
import appCss from '../../styles/globals.css?url'
import fontsCss from '../styles/fonts.css?url'
import dirInit from '../../public/dir-init.js?raw'
import themeInit from '../../public/theme-init.js?raw'
import embedBg from '../../public/embed-bg.js?raw'
import translateGuard from '../../public/translate-guard.js?raw'

// Client copies of NEXT_PUBLIC_* config, read per request like server-wrapper.js
// does at boot for Next. Shared code reads window.__RUNTIME_CONFIG__.
const EXTRA_CLIENT_VARS = ['LEARNHOUSE_PLATFORM_URL']

const getShellData = createServerFn({ method: 'GET' }).handler(async () => {
  const mode = await getInstanceMode()
  setServerDeploymentMode(mode)
  const runtimeConfig: Record<string, string> = {}
  for (const [key, value] of Object.entries(process.env)) {
    if (value !== undefined && (key.startsWith('NEXT_PUBLIC_') || EXTRA_CLIENT_VARS.includes(key))) runtimeConfig[key] = value
  }
  const tenant = (globalThis as { __lhStartTenant?: () => StartTenant | undefined }).__lhStartTenant?.() ?? null
  return { mode, runtimeConfig, tenant }
})

// "</script" inside an inline script would end it early.
const inline = (code: string) => code.replace(/<\/(script)/gi, '<\\/$1')

export const Route = createRootRouteWithContext<{ queryClient: QueryClient }>()({
  // Shell data never changes during a visit.
  staleTime: Infinity,
  loader: () => getShellData(),
  head: ({ loaderData }) => ({
    meta: [
      { charSet: 'utf-8' },
      { name: 'viewport', content: 'width=device-width, initial-scale=1, viewport-fit=cover' },
      { name: 'theme-color', content: '#ffffff' },
      { name: 'apple-mobile-web-app-capable', content: 'yes' },
      { name: 'format-detection', content: 'telephone=no' },
      { name: 'generator', content: 'LearnHouse' },
    ],
    links: [
      { rel: 'stylesheet', href: fontsCss },
      { rel: 'stylesheet', href: appCss },
    ],
    // Same order as app/layout.tsx: dir, theme, runtime config, embed bg,
    // translate guard; then the tenant for the client-side path rewrite.
    scripts: [
      { children: inline(dirInit) },
      { children: inline(themeInit) },
      { children: inline(`window.__RUNTIME_CONFIG__ = ${JSON.stringify(loaderData?.runtimeConfig ?? {})};`) },
      { children: inline(embedBg) },
      { children: inline(translateGuard) },
      { children: inline(`window.__LH_TENANT__ = ${JSON.stringify(loaderData?.tenant ?? null)};`) },
    ],
  }),
  shellComponent: RootDocument,
  component: RootComponent,
})

function RootDocument({ children }: { children: ReactNode }) {
  const data = Route.useLoaderData()
  // `dir` stays off <html>: dir-init.js sets it before paint and React must not
  // reconcile it back (see app/layout.tsx).
  return (
    <html lang="en" data-lh-mode={data?.mode} suppressHydrationWarning>
      <head>
        <HeadContent />
      </head>
      <body suppressHydrationWarning>
        {children}
        <Scripts />
      </body>
    </html>
  )
}

function RootComponent() {
  const router = useRouter()
  return (
    <Providers queryClient={router.options.context.queryClient}>
      <ImageFallbackGuard />
      <main>
        <Outlet />
      </main>
    </Providers>
  )
}
