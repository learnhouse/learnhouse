// The selection menu's AI requires Enterprise Edition.
import type React from 'react'

interface SelectionAIOptions {
  editor: any
  activity: any
  allowAI: boolean
  open: boolean
  setOpen: (_open: boolean) => void
}

export function useSelectionAI(_options: SelectionAIOptions): { button: React.ReactNode; panel: React.ReactNode } {
  return { button: null, panel: null }
}
