// Bare `next` is imported for types (Metadata, Viewport). Types erase; this
// module only keeps value imports of those names from failing.
export type Metadata = Record<string, unknown>
export type Viewport = Record<string, unknown>
export type ResolvingMetadata = Promise<Metadata>
export type MetadataRoute = Record<string, unknown>
export default {}
