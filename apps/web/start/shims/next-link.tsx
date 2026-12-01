// `next/link` on TanStack Router. Renders a plain <a> with the public href and
// navigates client-side when the target is served by the Start app; otherwise
// the browser does a normal page load (the ingress sends it to Next).

import { forwardRef, type AnchorHTMLAttributes, type MouseEvent, type ReactNode } from 'react'
import { useRouter } from '@tanstack/react-router'
import { isStartPath } from '../lib/paths'

type UrlObject = {
  pathname?: string | null
  query?: Record<string, string | number | boolean | ReadonlyArray<string> | null | undefined> | string | null
  hash?: string | null
}

export type LinkProps = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> & {
  href: string | UrlObject
  as?: string | UrlObject
  replace?: boolean
  scroll?: boolean
  prefetch?: boolean | 'auto' | null
  shallow?: boolean
  passHref?: boolean
  legacyBehavior?: boolean
  locale?: string | false
  children?: ReactNode
}

function formatHref(href: string | UrlObject): string {
  if (typeof href === 'string') return href
  let out = href.pathname ?? ''
  if (href.query) {
    const qs =
      typeof href.query === 'string'
        ? href.query
        : new URLSearchParams(
            Object.entries(href.query).flatMap(([k, v]) =>
              v == null ? [] : Array.isArray(v) ? v.map((x) => [k, String(x)]) : [[k, String(v)]],
            ),
          ).toString()
    if (qs) out += `?${qs.replace(/^\?/, '')}`
  }
  if (href.hash) out += href.hash.startsWith('#') ? href.hash : `#${href.hash}`
  return out
}

function sameOriginPath(href: string): URL | null {
  if (typeof window === 'undefined') return null
  try {
    const url = new URL(href, window.location.href)
    return url.origin === window.location.origin ? url : null
  } catch {
    return null
  }
}

const Link = forwardRef<HTMLAnchorElement, LinkProps>(function Link(
  { href, as, replace, scroll, prefetch, shallow: _shallow, passHref: _passHref, legacyBehavior: _legacy, locale: _locale, onClick, onMouseEnter, onFocus, children, ...rest },
  ref,
) {
  const router = useRouter()
  const target = formatHref(as ?? href)

  const preload = () => {
    if (prefetch === false) return
    const url = sameOriginPath(target)
    if (url && isStartPath(router, url.pathname)) {
      // href navigation: the target is a runtime string, not a typed route.
      void router.preloadRoute({ href: url.pathname + url.search } as never).catch(() => {})
    }
  }

  const handleClick = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e)
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    if (rest.target && rest.target !== '_self') return
    if (rest.download !== undefined) return
    const url = sameOriginPath(target)
    if (!url || !isStartPath(router, url.pathname)) return
    // Same page, only the hash changes: let the browser scroll.
    if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return
    e.preventDefault()
    void router.navigate({ href: url.pathname + url.search + url.hash, replace: !!replace, resetScroll: scroll !== false })
  }

  return (
    <a
      ref={ref}
      href={target}
      onClick={handleClick}
      onMouseEnter={(e) => { onMouseEnter?.(e); preload() }}
      onFocus={(e) => { onFocus?.(e); preload() }}
      {...rest}
    >
      {children}
    </a>
  )
})

export default Link
