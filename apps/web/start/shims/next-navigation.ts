// `next/navigation` on TanStack Router, so shared components run unchanged in
// the Start app while pages move over. Vite aliases the module here (see
// vite.config.ts); Next keeps the real one.
//
// Paths are PUBLIC paths (what the browser shows, e.g. /dash/courses), the
// same thing Next's hooks return under the proxy rewrite. Paths the Start app
// does not serve yet fall back to a full page load, so they reach Next.

import { useMemo } from 'react'
import {
  notFound as tsNotFound,
  redirect as tsRedirect,
  useLocation,
  useParams as useTsParams,
  useRouter as useTsRouter,
} from '@tanstack/react-router'
import { isStartPath, toPublicPathname } from '../lib/paths'
import { useLayoutSegment, useLayoutSegments } from './layout-segment'

type NavigateOptions = { scroll?: boolean }

export interface AppRouterInstance {
  push(href: string, options?: NavigateOptions): void
  replace(href: string, options?: NavigateOptions): void
  back(): void
  forward(): void
  refresh(): void
  prefetch(href: string): void
}

function navigateTo(router: ReturnType<typeof useTsRouter>, href: string, replace: boolean, options?: NavigateOptions) {
  const url = new URL(href, window.location.href)
  if (url.origin !== window.location.origin || !isStartPath(router, url.pathname)) {
    if (replace) window.location.replace(url.href)
    else window.location.assign(url.href)
    return
  }
  void router.navigate({
    href: url.pathname + url.search + url.hash,
    replace,
    resetScroll: options?.scroll !== false,
  })
}

export function useRouter(): AppRouterInstance {
  const router = useTsRouter()
  return useMemo<AppRouterInstance>(
    () => ({
      push: (href, options) => navigateTo(router, href, false, options),
      replace: (href, options) => navigateTo(router, href, true, options),
      back: () => router.history.back(),
      forward: () => router.history.forward(),
      // Next re-runs server components; here that means loaders.
      refresh: () => void router.invalidate(),
      prefetch: (href) => {
        const url = new URL(href, window.location.href)
        if (url.origin === window.location.origin && isStartPath(router, url.pathname)) {
          // href navigation: the target is a runtime string, not a typed route.
          void router.preloadRoute({ href: url.pathname + url.search } as never).catch(() => {})
        }
      },
    }),
    [router],
  )
}

export function usePathname(): string {
  const location = useLocation()
  return toPublicPathname(location)
}

export class ReadonlyURLSearchParams extends URLSearchParams {
  append(): void { throw new Error('ReadonlyURLSearchParams is read-only') }
  delete(): void { throw new Error('ReadonlyURLSearchParams is read-only') }
  set(): void { throw new Error('ReadonlyURLSearchParams is read-only') }
  sort(): void { throw new Error('ReadonlyURLSearchParams is read-only') }
}

export function useSearchParams(): ReadonlyURLSearchParams {
  const searchStr = useLocation({ select: (l) => l.searchStr })
  return useMemo(() => new ReadonlyURLSearchParams(searchStr), [searchStr])
}

export function useParams<T extends Record<string, string | string[]> = Record<string, string>>(): T {
  return useTsParams({ strict: false }) as unknown as T
}

export function useSelectedLayoutSegment(): string | null {
  return useLayoutSegment()
}

export function useSelectedLayoutSegments(): string[] {
  return useLayoutSegments()
}

export function redirect(url: string): never {
  throw tsRedirect({ href: url })
}

export function permanentRedirect(url: string): never {
  throw tsRedirect({ href: url, statusCode: 308 })
}

export function notFound(): never {
  throw tsNotFound()
}

export const RedirectType = { push: 'push', replace: 'replace' } as const
