// Without the Enterprise Edition the lesson keeps its own Ask AI (the children).
import React from 'react'

type Place =
  | { place: 'button'; onOpen: () => void }
  | { place: 'hover'; onClose: () => void; onSwitch: () => void }
  | { place: 'side'; onClose: () => void; onSwitch: () => void; isPhone: boolean; height: string; top: string }

export function LessonAssistant({ children }: Place & { activity: any; children?: React.ReactNode }) {
  return <>{children}</>
}
