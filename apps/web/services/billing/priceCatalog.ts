// Shapes the public price catalog served by GET /api/billing/prices.
//
// The catalog lists only what is on sale today, so anyone reading the endpoint
// (the pricing page, partner sites, AI agents) sees the same plans as the
// public pricing page. Retired plans and packs are left out entirely: an
// organization still on one reads its price from its own subscription.
//
// Pure (no server-only imports) so it can be unit tested on its own.

/** Plans whose limits are listed: the ones on sale, plus Enterprise (sold through sales). */
export const CURRENT_LIMIT_PLANS: ReadonlySet<string> = new Set(["standard", "pro", "business", "enterprise"]);

export interface PriceCatalog<P, K, L> {
  plans: Record<string, P>;
  packs: Record<string, K>;
  limits: Record<string, L>;
}

function pick<T>(all: Record<string, T> | undefined, keep: (_id: string) => boolean): Record<string, T> {
  const out: Record<string, T> = {};
  for (const [id, value] of Object.entries(all ?? {})) {
    if (keep(id)) out[id] = value;
  }
  return out;
}

export function onSalePriceCatalog<P, K, L>(
  input: PriceCatalog<P, K, L>,
  retired: { plans: ReadonlySet<string>; packs: ReadonlySet<string> },
): PriceCatalog<P, K, L> {
  return {
    plans: pick(input.plans, (id) => !retired.plans.has(id)),
    packs: pick(input.packs, (id) => !retired.packs.has(id)),
    limits: pick(input.limits, (id) => CURRENT_LIMIT_PLANS.has(id)),
  };
}
