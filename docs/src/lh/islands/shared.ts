// Wire format shared by the server renderer and the browser runtime.
//
// A client component ('use client' module) rendered from server code becomes
// an island: an <lh-island> element holding its server HTML plus the props it
// needs to hydrate. Props follow the same rules as React Server Components:
//
// - plain JSON values, Dates, undefined, Maps and Sets are encoded as data;
// - an element whose type is another client component is sent as a reference
//   (module + export + props), so it renders inside this island's React tree
//   and keeps its context (e.g. a provider wrapping a client child);
// - host elements ('div', fragments) are sent as structure when they contain
//   client references, otherwise they become slots;
// - anything else (server components) is rendered once on the server into an
//   <lh-slot> and handed back to the browser as static HTML.

export const ISLAND_TAG = 'lh-island';
export const SLOT_TAG = 'lh-slot';

/** Encoded value. Arrays and objects hold encoded values. */
export type Encoded =
  | null
  | boolean
  | number
  | string
  | Encoded[]
  | { [key: string]: Encoded };

// Tagged objects use a key no real prop object has.
export const TAG = '$lh';

export type Tagged =
  | { $lh: 'u' } // undefined
  | { $lh: 'd'; v: string } // Date
  | { $lh: 'm'; v: [Encoded, Encoded][] } // Map
  | { $lh: 's'; v: Encoded[] } // Set
  | { $lh: 'n'; v: 'NaN' | 'Infinity' | '-Infinity' } // non-finite number
  | { $lh: 'o'; v: { [key: string]: Encoded } } // object that itself has a $lh key
  | { $lh: 'slot'; id: string } // server-rendered HTML
  | { $lh: 'c'; m: string; x: string; k: string | null; p: { [key: string]: Encoded } } // client component element
  | { $lh: 'h'; t: string; k: string | null; p: { [key: string]: Encoded } } // host element
  | { $lh: 'f'; k: string | null; c: Encoded }; // fragment

export const BRIDGE_ATTR = 'data-ctx';
