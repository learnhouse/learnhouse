// OSS stub: AI requires Enterprise Edition. Nothing has a price.
const estimate = (_key: string, _units?: number, _extra?: Record<string, number>): number | null => null

export function useAICreditPrices(_orgId?: number) {
  return { prices: undefined, estimate, isLoading: false }
}
