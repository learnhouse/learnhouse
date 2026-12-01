import { createRouter } from '@tanstack/react-router'
import { setupRouterSsrQueryIntegration } from '@tanstack/react-router-ssr-query'
import { makeQueryClient } from '../lib/query/client'
import { routeTree } from './routeTree.gen'
import { currentSlug, toInternal, toPublic } from './lib/paths'
import { NotFoundPage, RouteErrorPage, RoutePending } from './components/RouteStates'

export function getRouter() {
  // One React Query cache per request on the server, one per tab in the browser,
  // shared by route loaders and the existing useQuery hooks.
  const queryClient = makeQueryClient()
  const router = createRouter({
    routeTree,
    context: { queryClient },
    scrollRestoration: true,
    // Plain string values, like Next's searchParams and URLSearchParams
    // (TanStack's default JSON-parses them, turning ?page=2 into a number).
    parseSearch: (searchStr) => {
      const out: Record<string, string | string[]> = {}
      for (const [key, value] of new URLSearchParams(searchStr)) {
        const prev = out[key]
        out[key] = prev === undefined ? value : Array.isArray(prev) ? [...prev, value] : [prev, value]
      }
      return out
    },
    stringifySearch: (search) => {
      const qs = new URLSearchParams()
      for (const [key, value] of Object.entries(search)) {
        if (value === undefined || value === null) continue
        for (const v of Array.isArray(value) ? value : [value]) qs.append(key, String(v))
      }
      const str = qs.toString()
      return str ? `?${str}` : ''
    },
    defaultPreload: 'intent',
    // React Query owns caching; loaders only warm it.
    defaultPreloadStaleTime: 0,
    defaultPendingComponent: RoutePending,
    // Show pending UI only when a load is actually slow, and never hold it on
    // screen after the page is ready (the 500 ms default floor delayed every
    // dashboard load by half a second).
    defaultPendingMs: 300,
    defaultPendingMinMs: 0,
    defaultErrorComponent: RouteErrorPage,
    defaultNotFoundComponent: NotFoundPage,
    // The browser shows /dash/...; routes live under /orgs/$orgslug/... (see lib/paths).
    rewrite: {
      input: ({ url }) => {
        const internal = toInternal(url.pathname, currentSlug())
        if (!internal) return undefined
        url.pathname = internal
        return url
      },
      output: ({ url }) => {
        const pub = toPublic(url.pathname)
        if (!pub) return undefined
        url.pathname = pub
        return url
      },
    },
  })
  // Providers mounts the QueryClientProvider (it also runs under Next).
  setupRouterSsrQueryIntegration({ router, queryClient, wrapQueryClient: false })
  return router
}

declare module '@tanstack/react-router' {
  interface Register {
    router: ReturnType<typeof getRouter>
  }
}
