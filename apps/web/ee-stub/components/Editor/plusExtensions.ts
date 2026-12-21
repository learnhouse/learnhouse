// No Enterprise Edition blocks. Pages holding them still load: see
// components/Objects/Editor/Extensions/Plus/keptNodes.ts.
import type { PlusExtensionFactory } from '@components/Objects/Editor/Extensions/Plus/types'

export const eePlusExtensions: PlusExtensionFactory = () => []
