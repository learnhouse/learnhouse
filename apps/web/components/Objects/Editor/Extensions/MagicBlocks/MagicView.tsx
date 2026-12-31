'use client'
/*
 How a Magic block is shown: the sandboxed document in the page, a full-screen
 view, and the read-only block an author sees when this edition cannot
 generate one.
*/
import { NodeViewWrapper, type NodeViewProps } from '@tiptap/react'
import React from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { ArrowsIn, ArrowsOut } from '@phosphor-icons/react'
import EditorBlockFrame from '@components/Objects/Editor/Blocks/ui/EditorBlockFrame'
import { buttonClass } from '@components/Dashboard/Shared/DashKit/buttons'
import MagicBlockPreview from './MagicBlockPreview'

export function MagicLearnerView({ html, height }: { html: string; height: number }) {
  const { t } = useTranslation()
  const [full, setFull] = React.useState(false)
  return (
    <NodeViewWrapper className="block-magic w-full">
      <div className="group relative">
        <div className="overflow-hidden rounded-xl" style={{ height: `min(${height}px, 85vh)` }}>
          <MagicBlockPreview htmlContent={html} />
        </div>
        <button
          type="button"
          onClick={() => setFull(true)}
          className="absolute end-2 top-2 rounded-lg bg-black/50 p-2 opacity-0 transition-colors hover:bg-black/70 focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100"
          aria-label={t('editor.blocks.common.expand')}
          title={t('editor.blocks.common.expand')}
        >
          <ArrowsOut weight="duotone" className="h-4 w-4 text-white" />
        </button>
      </div>
      {full && <FullscreenMagic html={html} onClose={() => setFull(false)} />}
    </NodeViewWrapper>
  )
}

/** Full-screen view (a portal, not a Radix dialog, so node views are left alone). */
export function FullscreenMagic({ html, onClose }: { html: string; onClose: () => void }) {
  const { t } = useTranslation()
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [onClose])
  if (typeof document === 'undefined') return null
  return createPortal(
    <div
      className="fixed inset-0 flex bg-black/50 p-2 sm:p-6"
      style={{ zIndex: 'var(--z-modal)' }}
      role="dialog"
      aria-modal="true"
      aria-label={t('editor.blocks.magic_block_content.interactive_element')}
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
      data-testid="magic-fullscreen"
    >
      <div className="relative flex min-h-0 w-full flex-col overflow-hidden rounded-2xl bg-white shadow-[0_24px_60px_rgba(0,0,0,0.25)]">
        <button
          type="button"
          onClick={onClose}
          className={buttonClass('secondary', 'sm', 'absolute end-3 top-3 z-10')}
        >
          <ArrowsIn size={13} />
          {t('common.close', 'Close')}
        </button>
        <div className="min-h-0 flex-1">
          <MagicBlockPreview htmlContent={html} />
        </div>
      </div>
    </div>,
    document.body,
  )
}

/** In the editor without the generator: the block can be moved, copied and deleted, its content stays as it is. */
export function MagicReadOnlyBlock({ node, editor, getPos, selected }: NodeViewProps) {
  const { htmlContent, height } = node.attrs
  return (
    <NodeViewWrapper className="block-magic w-full">
      <EditorBlockFrame editable node={node} editor={editor} getPos={getPos} selected={selected} tone="neutral">
        <div className="overflow-hidden rounded-xl" style={{ height: height || 400 }}>
          <MagicBlockPreview htmlContent={htmlContent} />
        </div>
      </EditorBlockFrame>
    </NodeViewWrapper>
  )
}
