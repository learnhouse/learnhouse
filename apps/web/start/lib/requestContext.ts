// Per-request tenancy for the Start server: what the middleware resolved,
// readable from anywhere below it (router rewrite, next/headers shim, loaders).
// Node's AsyncLocalStorage keeps concurrent requests apart. Browser code never
// calls these: the client reads window.__LH_TENANT__ instead.

import type { StartTenant } from './paths'

export interface RequestTenancy {
  tenant: StartTenant
  /** Request headers with the router's own x-lh-* values (client copies dropped). */
  headers: Headers
}

type Store = { getStore(): RequestTenancy | undefined; run<T>(value: RequestTenancy, fn: () => T): T }
let store: Store | undefined

export async function tenancyStore(): Promise<Store> {
  if (!store) {
    const { AsyncLocalStorage } = await import('node:async_hooks')
    store = new AsyncLocalStorage<RequestTenancy>() as unknown as Store
    const g = globalThis as { __lhStartTenant?: () => StartTenant | undefined; __lhStartHeaders?: () => Headers | undefined }
    g.__lhStartTenant = () => store?.getStore()?.tenant
    g.__lhStartHeaders = () => store?.getStore()?.headers
  }
  return store
}
