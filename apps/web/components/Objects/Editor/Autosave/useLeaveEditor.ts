'use client'
import React from 'react'

/**
 * For the surface around an embedded editor, before it takes the editor away:
 * saves what is not saved yet. When that fails it asks whether to leave
 * anyway, or stays without asking (`ask: false`). False: keep the editor.
 */
export type LeaveEditor = (_options?: { ask?: boolean }) => Promise<boolean>

/**
 * Edits leave with a save, whichever way an embedded editor goes. The surface
 * around it calls `LeaveEditor` first; an editor removed without that saves
 * on the way out, and says so when it can't.
 */
export function useLeaveEditor({
  editor,
  enabled,
  saveOnUnmount,
  hasChanges,
  save,
  confirmLeave,
  onLost,
  onHandle,
}: {
  editor: any
  enabled: boolean
  /** False when something else saves an editor that is removed. */
  saveOnUnmount: boolean
  /** Edits that are not on the server. */
  hasChanges: () => boolean
  save: () => Promise<boolean>
  confirmLeave: () => boolean
  onLost: () => void
  onHandle?: (_leave: LeaveEditor | null) => void
}): LeaveEditor {
  const latest = React.useRef({ saveOnUnmount, hasChanges, save, confirmLeave, onLost })
  React.useEffect(() => {
    latest.current = { saveOnUnmount, hasChanges, save, confirmLeave, onLost }
  })
  // Leaving without saving was chosen, for the document as it is now.
  const givenUp = React.useRef(false)
  React.useEffect(() => {
    if (!editor) return
    const onUpdate = () => {
      givenUp.current = false
    }
    editor.on('update', onUpdate)
    return () => editor.off('update', onUpdate)
  }, [editor])

  const leave = React.useCallback<LeaveEditor>(async ({ ask = true } = {}) => {
    if (givenUp.current || !latest.current.hasChanges()) return true
    if (await latest.current.save().catch(() => false)) return true
    if (!ask || !latest.current.confirmLeave()) return false
    givenUp.current = true
    return true
  }, [])

  React.useEffect(() => {
    if (!enabled || !editor || !onHandle) return
    onHandle(leave)
    return () => onHandle(null)
  }, [enabled, editor, onHandle, leave])

  React.useEffect(() => {
    if (!enabled || !editor) return
    return () => {
      const now = latest.current
      if (!now.saveOnUnmount || givenUp.current || !now.hasChanges()) return
      now.save().catch(() => false).then((saved) => {
        if (!saved) now.onLost()
      })
    }
  }, [enabled, editor])

  return leave
}
