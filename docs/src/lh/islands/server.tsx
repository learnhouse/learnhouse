import React, { createContext, createElement, Fragment, isValidElement, useContext } from 'react';
import { BRIDGE_ATTR, ISLAND_TAG, SLOT_TAG, TAG, type Encoded } from './shared';
import { bridgedContexts } from './bridge';

// Server half of the island system. A 'use client' module imported from
// server code is swapped for a proxy (see vite-plugin.ts) whose component
// exports are wrapped with `island()`. Rendering a wrapped component outside
// any island emits an <lh-island> with the component's HTML and its encoded
// props; inside an island it renders normally, since it is part of that
// island's client tree.

/** True while rendering inside an island's own client tree. */
const InsideIsland = createContext(false);

export type IslandMeta = { module: string; exportName: string; Component: React.ComponentType<any> };
type Wrapped = React.FC<any> & { __lhIsland: IslandMeta };

/** Per-page state, created fresh for every page render. */
export class PageIslands {
  private next = 0;
  /** Client modules with at least one island on the page. */
  readonly modules = new Set<string>();
  /** Message paths client components on this page asked for (<ClientIntl include>). */
  readonly intlInclude = new Set<string>();
  readonly intlExclude = new Set<string>();
  uid() {
    return (this.next++).toString(36);
  }
}

export const PageIslandsContext = createContext<PageIslands | null>(null);

function isIsland(type: unknown): type is Wrapped {
  return (typeof type === 'function' || (typeof type === 'object' && type !== null)) && '__lhIsland' in (type as object);
}

export function islandMeta(type: unknown): IslandMeta | null {
  return isIsland(type) ? type.__lhIsland : null;
}

/** Does this host element or fragment hold a client component somewhere in its props? */
function containsClient(value: unknown, depth = 0): boolean {
  if (depth > 50) return false;
  if (Array.isArray(value)) return value.some((v) => containsClient(v, depth + 1));
  if (!isValidElement(value)) return false;
  if (isIsland(value.type)) return true;
  if (typeof value.type !== 'string' && value.type !== Fragment) return false;
  const props = value.props as Record<string, unknown>;
  return Object.values(props).some((v) => containsClient(v, depth + 1));
}

type EncodeState = { prefix: string; n: number; slots: Map<string, React.ReactNode> };

/**
 * Encode one prop value. Returns the wire form and the value to render on
 * the server in its place (server elements wrapped in <lh-slot>).
 */
function encode(value: unknown, state: EncodeState, path: string): [Encoded, unknown] {
  if (value === undefined) return [{ [TAG]: 'u' }, undefined];
  if (value === null || typeof value === 'boolean' || typeof value === 'string') return [value as Encoded, value];
  if (typeof value === 'number') {
    if (Number.isFinite(value)) return [value, value];
    return [{ [TAG]: 'n', v: String(value) }, value];
  }
  if (typeof value === 'bigint' || typeof value === 'symbol') {
    throw new Error(`Cannot pass a ${typeof value} to a client component (${path})`);
  }
  if (typeof value === 'function') {
    throw new Error(
      `Functions cannot be passed to client components (prop ${path}: ${value.name || 'anonymous'}). ` +
        'Same rule as React Server Components.',
    );
  }
  if (value instanceof Date) return [{ [TAG]: 'd', v: value.toISOString() }, value];
  if (Array.isArray(value)) {
    const enc: Encoded[] = [];
    const ssr: unknown[] = [];
    value.forEach((v, i) => {
      const [e, s] = encode(v, state, `${path}[${i}]`);
      enc.push(e);
      ssr.push(s);
    });
    return [enc, ssr];
  }
  if (value instanceof Map) {
    const entries = [...value.entries()].map(([k, v], i) => [encode(k, state, `${path}<key ${i}>`)[0], encode(v, state, `${path}<${i}>`)[0]] as [Encoded, Encoded]);
    return [{ [TAG]: 'm', v: entries as unknown as Encoded }, value];
  }
  if (value instanceof Set) {
    return [{ [TAG]: 's', v: [...value].map((v, i) => encode(v, state, `${path}<${i}>`)[0]) }, value];
  }
  if (isValidElement(value)) return encodeElement(value, state, path);
  if (typeof value === 'object') {
    const proto = Object.getPrototypeOf(value);
    if (proto !== Object.prototype && proto !== null) {
      throw new Error(`Only plain objects can be passed to client components (prop ${path}).`);
    }
    const enc: Record<string, Encoded> = {};
    const ssr: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      const [e, s] = encode(v, state, `${path}.${k}`);
      enc[k] = e;
      ssr[k] = s;
    }
    if (TAG in enc) return [{ [TAG]: 'o', v: enc }, ssr];
    return [enc, ssr];
  }
  throw new Error(`Unsupported prop value at ${path}`);
}

function encodeProps(props: Record<string, unknown>, state: EncodeState, path: string) {
  const enc: Record<string, Encoded> = {};
  const ssr: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(props)) {
    const [e, s] = encode(v, state, `${path}.${k}`);
    enc[k] = e;
    ssr[k] = s;
  }
  return [enc, ssr] as const;
}

function encodeElement(el: React.ReactElement, state: EncodeState, path: string): [Encoded, unknown] {
  const key = el.key ?? null;
  const props = el.props as Record<string, unknown>;
  const meta = islandMeta(el.type);
  if (meta) {
    const [p, ssrProps] = encodeProps(props, state, `${path}<${meta.exportName}>`);
    return [
      { [TAG]: 'c', m: meta.module, x: meta.exportName, k: key, p },
      createElement(el.type as React.FC, { ...ssrProps, key }),
    ];
  }
  if ((typeof el.type === 'string' || el.type === Fragment) && containsClient(el)) {
    const [p, ssrProps] = encodeProps(props, state, `${path}<${String(el.type === Fragment ? 'Fragment' : el.type)}>`);
    if (el.type === Fragment) {
      return [{ [TAG]: 'f', k: key, c: p.children ?? null }, createElement(Fragment, { key }, ssrProps.children as React.ReactNode)];
    }
    return [{ [TAG]: 'h', t: el.type as string, k: key, p }, createElement(el.type as string, { ...ssrProps, key })];
  }
  const id = `${state.prefix}.${(state.n++).toString(36)}`;
  state.slots.set(id, el);
  return [{ [TAG]: 'slot', id }, createElement(SlotOut, { key, id, rendered: renderedSlots(state), children: el })];
}

const renderedMap = new WeakMap<EncodeState, Set<string>>();
function renderedSlots(state: EncodeState) {
  let set = renderedMap.get(state);
  if (!set) {
    set = new Set();
    renderedMap.set(state, set);
  }
  return set;
}

function SlotOut({ id, rendered, children }: { id: string; rendered: Set<string>; children: React.ReactNode }) {
  rendered.add(id);
  return createElement(SLOT_TAG, { 'data-s': id }, createElement(InsideIsland.Provider, { value: false }, children));
}

/** Slots the client component did not render on the server (e.g. a closed tab), kept for later. */
function SlotTemplates({ state }: { state: EncodeState }) {
  const rendered = renderedSlots(state);
  const missing = [...state.slots].filter(([id]) => !rendered.has(id));
  if (missing.length === 0) return null;
  return createElement(
    Fragment,
    null,
    missing.map(([id, el]) =>
      createElement('template', { key: id, 'data-lh-t': id }, createElement(InsideIsland.Provider, { value: false }, el)),
    ),
  );
}

function readBridged(): Record<string, Encoded> | null {
  let out: Record<string, Encoded> | null = null;
  for (const b of bridgedContexts()) {
    // Hooks run in a fixed order: the registry only grows at module load.
    // eslint-disable-next-line react-hooks/rules-of-hooks
    const value = useContext(b.context);
    if (value === b.defaultValue) continue;
    try {
      const state: EncodeState = { prefix: 'ctx', n: 0, slots: new Map() };
      const [enc] = encode(value, state, `context ${b.id}`);
      if (state.slots.size > 0) throw new Error('context values cannot hold server elements');
      (out ??= {})[b.id] = enc;
    } catch (err) {
      throw new Error(`Context "${b.id}" crosses an island boundary but its value cannot be serialized: ${(err as Error).message}`, { cause: err });
    }
  }
  return out;
}

/** Wrap one export of a 'use client' module. Non-components pass through. */
export function island<T>(value: T, module: string, exportName: string): T {
  const looksLikeComponent =
    (typeof value === 'function' && /^[A-Z]/.test(exportName === 'default' ? (value as { name?: string }).name || 'Default' : exportName)) ||
    (typeof value === 'object' && value !== null && '$$typeof' in (value as object) && (exportName === 'default' || /^[A-Z]/.test(exportName)));
  if (!looksLikeComponent) return value;
  const Component = value as unknown as React.ComponentType<any>;
  const meta: IslandMeta = { module, exportName, Component };

  const Island = ((props: Record<string, unknown>) => {
    const inside = useContext(InsideIsland);
    const bridged = readBridged();
    const page = useContext(PageIslandsContext);
    if (inside || !page) return createElement(Component, props);
    page.modules.add(module);
    const state: EncodeState = { prefix: page.uid(), n: 0, slots: new Map() };
    const { children, ...rest } = props;
    const [enc, ssrProps] = encodeProps(children === undefined ? rest : props, state, exportName);
    return createElement(
      ISLAND_TAG,
      {
        'data-c': module,
        'data-x': exportName,
        'data-p': JSON.stringify(enc),
        ...(bridged ? { [BRIDGE_ATTR]: JSON.stringify(bridged) } : {}),
      },
      createElement(InsideIsland.Provider, { value: true }, createElement(Component, ssrProps)),
      createElement(SlotTemplates, { state }),
    );
  }) as Wrapped;
  Island.displayName = `Island(${(Component as { displayName?: string; name?: string }).displayName || (Component as { name?: string }).name || exportName})`;
  Island.__lhIsland = meta;
  return Island as unknown as T;
}
