'use client'
import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'

// Inline field for a short text, such as what a chapter covers. Enter or leaving
// the field keeps it (staged for the header Save, and empty is fine); Shift+Enter
// starts a new line; Escape puts the old text back.
export function InlineTextEditor({
  initial,
  placeholder,
  maxLength = 500,
  onCommit,
  onCancel,
}: {
  initial: string
  placeholder: string
  maxLength?: number
  onCommit: (text: string) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const [value, setValue] = useState(initial)
  const cancelled = React.useRef(false)

  return (
    <div className="flex max-w-2xl items-end gap-2">
      <textarea
        autoFocus
        rows={2}
        value={value}
        maxLength={maxLength}
        placeholder={placeholder}
        aria-label={placeholder}
        onChange={(e) => setValue(e.target.value)}
        onFocus={(e) => e.currentTarget.setSelectionRange(initial.length, initial.length)}
        onBlur={() => {
          if (!cancelled.current) onCommit(value.trim())
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault()
            e.currentTarget.blur()
          } else if (e.key === 'Escape') {
            e.preventDefault()
            e.stopPropagation()
            cancelled.current = true
            onCancel()
          }
        }}
        // Keep drag-and-drop from grabbing key presses and clicks in the field.
        onMouseDown={(e) => e.stopPropagation()}
        className="field-sizing-content max-h-40 min-h-[3.25rem] w-full min-w-0 resize-none rounded-lg bg-white px-2.5 py-1.5 text-[13px] leading-relaxed text-neutral-900 outline-hidden ring-2 ring-neutral-900/15 placeholder:text-neutral-400"
      />
      <span className="hidden whitespace-nowrap pb-1.5 text-[11px] text-neutral-400 sm:inline">
        {t('dashboard.courses.editor.content.rename_hint')}
      </span>
    </div>
  )
}
