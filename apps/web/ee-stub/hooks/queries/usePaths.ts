import type { Path } from '@ee/services/paths/paths'

// OSS stub: learning paths require Enterprise Edition. Nobody follows any.
export function useMyPaths(_orgId?: number) {
  return { data: undefined as Path[] | undefined, isLoading: false }
}

export function useMyPathCertificates(_enabled = true) {
  return { data: undefined as any[] | undefined, isLoading: false }
}
