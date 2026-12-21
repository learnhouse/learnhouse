// Single registration point for the Editor Plus blocks (EDITOR_PLUS_SPEC.md).
// Wired into Editor.tsx, EditorPreview.tsx and activityExtensions.ts; the
// slash menu items live in ./slashItems (editor only). Builders only edit
// their own sub-barrel.
import type { AnyExtension } from '@tiptap/core'
import { tableExtensions } from './tables'
import { layoutExtensions } from './layout'
import { mediaExtensions } from './media'
import { upgradesExtensions } from './upgrades'
import { eePlusExtensions } from '@ee/components/Editor/plusExtensions'
import { keptNodes } from './keptNodes'
import type { PlusContext } from './types'

export type { PlusContext, PlusMode } from './types'

export function plusExtensions(ctx: PlusContext): AnyExtension[] {
  // Blocks the Enterprise Edition adds; pages holding them still load without it.
  const ee = eePlusExtensions(ctx)
  return [
    ...tableExtensions(ctx),
    ...layoutExtensions(ctx),
    ...mediaExtensions(ctx),
    ...ee,
    ...keptNodes(ee),
    ...upgradesExtensions(ctx),
  ]
}
