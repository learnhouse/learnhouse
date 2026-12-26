import React from 'react'

// OSS stub: the AI editor requires Enterprise Edition. Its panel never opens.
export type AIEditorStateTypes = {
  isModalOpen: boolean
  isSidePanelOpen: boolean
}

const CLOSED: AIEditorStateTypes = { isModalOpen: false, isSidePanelOpen: false }

export default function AIEditorProvider({ children }: { children: React.ReactNode }) {
  return <>{children}</>
}

export function useAIEditor(): any {
  return CLOSED
}

const ignore = (_action: any) => {}

export function useAIEditorDispatch(): any {
  return ignore
}
