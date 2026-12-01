// Public paths the Start app serves. The production ingress (infra chart),
// the local gateway and the client-side link shim all use this list, so a page
// moves to Start by adding its prefix here and nowhere else.

export const START_PREFIXES = ['/dash', '/_start', '/_serverFn'] as const

export function isStartPublicPath(pathname: string): boolean {
  return START_PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`))
}
