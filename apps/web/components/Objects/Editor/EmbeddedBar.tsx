'use client'

// The editor's bar when it sits inside another surface (a panel): the block
// tools and the save state, without the page's own navigation.

import React from 'react'
import dynamic from 'next/dynamic'

import type { CollabSession } from './Collab/collabRuntime'
import { useCollabSnapshot } from './Collab/CollabContext'
import { collabSaveState } from './Collab/CollabHeaderControls'
import SaveIndicator, { type SaveState } from './Header/SaveIndicator'

const ToolbarButtons = dynamic(() => import('./Toolbar/ToolbarButtons').then((m) => m.ToolbarButtons), { ssr: false, loading: () => null })

export default function EmbeddedBar({ editor, collab, save }: { editor: any; collab?: CollabSession | null; save: SaveState }) {
  return (
    <div className="activity-editor-embedded-bar" data-testid="editor-embedded-bar">
      <div className="min-w-0 flex-1">
        <ToolbarButtons editor={editor} />
      </div>
      {collab ? <LiveSave session={collab} /> : <SaveIndicator state={save} />}
    </div>
  )
}

function LiveSave({ session }: { session: CollabSession }) {
  return <SaveIndicator state={collabSaveState(useCollabSnapshot(session))} />
}
