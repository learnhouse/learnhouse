import type { Context } from 'react';

// React context does not cross island boundaries: each island is its own
// React root in the browser. A context whose provider can wrap other islands
// (a client provider around server-rendered children, as RSC allows) is
// registered here. The server records its value on every island rendered
// inside the provider, and the browser wraps that island in a provider with
// the same value. Values must be serializable props.

type Bridged = { id: string; context: Context<unknown>; defaultValue: unknown };

const registry: Bridged[] = [];

export function bridgeContext<T>(id: string, context: Context<T>, defaultValue: T): Context<T> {
  if (!registry.some((b) => b.id === id)) {
    registry.push({ id, context: context as Context<unknown>, defaultValue });
  }
  return context;
}

export function bridgedContexts(): readonly Bridged[] {
  return registry;
}

export function bridgedContext(id: string): Bridged | undefined {
  return registry.find((b) => b.id === id);
}
