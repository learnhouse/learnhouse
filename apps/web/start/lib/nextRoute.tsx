// Runs an App Router page or layout module as a TanStack route, unchanged:
// params and searchParams arrive as promises like in Next, async (server)
// components are awaited in the route loader and their element rendered by the
// component, and `metadata` / `generateMetadata` become the route's head.
//
// This is the bridge for moving a page: the Start route file imports the Next
// module through it. A page that moves to native loaders drops the adapter.

import type { ComponentType, ReactElement, ReactNode } from 'react'
import { Outlet, useMatch } from '@tanstack/react-router'
import { LayoutSegmentScope } from '../shims/layout-segment'

type AnyProps = Record<string, unknown>
type Params = Record<string, string>
type Search = Record<string, string | string[]>

type Metadata = {
  title?: string | { default?: string; absolute?: string; template?: string } | null
  description?: string | null
  robots?: string | { index?: boolean; follow?: boolean } | null
}

// Next modules type their own params ({ orgslug: string } etc.) and may return
// nothing (redirect-only pages), so the adapter accepts any page signature.
/* eslint-disable @typescript-eslint/no-explicit-any */
export interface NextPageModule {
  default: (props: any) => any
  metadata?: any
  generateMetadata?: (props: any) => any
}
/* eslint-enable @typescript-eslint/no-explicit-any */

const isAsync = (fn: unknown) => typeof fn === 'function' && fn.constructor?.name === 'AsyncFunction'

// Already-settled promises React's use() reads synchronously. A plain
// Promise.resolve() suspends once (React hasn't seen it settle), and a
// committed fallback then holds the page back by React's ~300 ms reveal throttle.
type Settled<T> = Promise<T> & { status: 'fulfilled'; value: T }
function settled<T>(value: T): Settled<T> {
  const p = Promise.resolve(value) as Settled<T>
  p.status = 'fulfilled'
  p.value = value
  return p
}

function nextProps(params: Params, search: Search, extra?: AnyProps) {
  return { params: settled(params), searchParams: settled(search), ...extra }
}

function headFromMetadata(meta: Metadata | undefined) {
  if (!meta) return {}
  const title =
    typeof meta.title === 'string' ? meta.title : meta.title?.absolute ?? meta.title?.default ?? undefined
  const robots =
    typeof meta.robots === 'string'
      ? meta.robots
      : meta.robots
        ? `${meta.robots.index === false ? 'noindex' : 'index'}, ${meta.robots.follow === false ? 'nofollow' : 'follow'}`
        : undefined
  return {
    meta: [
      ...(title ? [{ title }] : []),
      ...(meta.description ? [{ name: 'description', content: meta.description }] : []),
      ...(robots ? [{ name: 'robots', content: robots }] : []),
    ],
  }
}

async function resolveMetadata(mod: NextPageModule, params: Params, search: Search) {
  if (mod.generateMetadata) {
    try {
      return await mod.generateMetadata(nextProps(params, search))
    } catch {
      return mod.metadata
    }
  }
  return mod.metadata
}

type LoaderArgs = { params: Params; deps: { search: Search } }

/** Route options for a Next `page.tsx` module. */
export function nextPage(mod: NextPageModule) {
  const Page = mod.default
  const needsLoader = isAsync(Page) || !!mod.generateMetadata || !!mod.metadata
  return {
    // Loaders may return React elements (awaited server components): browser only.
    ssr: false as const,
    loaderDeps: ({ search }: { search: Search }) => ({ search }),
    loader: needsLoader
      ? async ({ params, deps }: LoaderArgs) => {
          const [element, metadata] = await Promise.all([
            isAsync(Page) ? (Page as (p: AnyProps) => Promise<ReactElement>)(nextProps(params, deps.search)) : null,
            resolveMetadata(mod, params, deps.search),
          ])
          return { element, metadata: metadata ?? null }
        }
      : undefined,
    head: ({ loaderData }: { loaderData?: { metadata: Metadata | null } }) => headFromMetadata(loaderData?.metadata ?? undefined),
    component: function NextPage() {
      const match = useMatch({ strict: false })
      const data = match.loaderData as { element: ReactElement | null } | undefined
      if (data?.element) return data.element
      const PageComponent = Page as ComponentType<AnyProps>
      return <PageComponent {...nextProps(match.params as Params, match.search as Search)} />
    },
  }
}

/** Route options for a Next `layout.tsx` module (children = the child routes). */
export function nextLayout(mod: NextPageModule) {
  const Layout = mod.default
  const async = isAsync(Layout)
  return {
    ssr: false as const,
    loader: async || mod.generateMetadata || mod.metadata
      ? async ({ params }: { params: Params }) => {
          const [element, metadata] = await Promise.all([
            async ? (Layout as (p: AnyProps) => Promise<ReactElement>)(nextProps(params, {}, { children: <Outlet /> })) : null,
            resolveMetadata(mod, params, {}),
          ])
          return { element, metadata: metadata ?? null }
        }
      : undefined,
    head: ({ loaderData }: { loaderData?: { metadata: Metadata | null } }) => headFromMetadata(loaderData?.metadata ?? undefined),
    component: function NextLayoutRoute() {
      const match = useMatch({ strict: false })
      const data = match.loaderData as { element: ReactElement | null } | undefined
      const LayoutComponent = Layout as ComponentType<AnyProps & { children: ReactNode }>
      const content: ReactNode = data?.element ?? (
        <LayoutComponent {...nextProps(match.params as Params, {})}>
          <Outlet />
        </LayoutComponent>
      )
      return <LayoutSegmentScope base={match.pathname}>{content}</LayoutSegmentScope>
    },
  }
}
