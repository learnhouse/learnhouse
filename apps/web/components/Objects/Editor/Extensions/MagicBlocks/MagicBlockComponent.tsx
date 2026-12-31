'use client'
/*
 Magic block: interactive HTML in a sandboxed frame. Learners get the frame;
 authors get the editor of the edition they run.
*/
import React from 'react'
import type { NodeViewProps } from '@tiptap/react'
import { useEditorProvider } from '@components/Contexts/Editor/EditorContext'
import MagicEditor from '@ee/components/Objects/Editor/Extensions/MagicBlocks/MagicEditor'
import { MagicLearnerView } from './MagicView'

function MagicBlockComponent(props: NodeViewProps) {
  const editorState = useEditorProvider() as { isEditable: boolean }
  if (editorState?.isEditable) return <MagicEditor {...(props as any)} />
  const { htmlContent, height } = props.node.attrs
  return htmlContent ? <MagicLearnerView html={htmlContent} height={height || 400} /> : null
}

export default MagicBlockComponent
