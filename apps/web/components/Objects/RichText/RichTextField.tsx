'use client'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Code, LinkSimple, Sigma } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { hasRichText } from '@/lib/rich-text/parse'
import { formatSelection, type RichFormat } from '@/lib/rich-text/format'
import RichText from './RichText'

/*
 Wraps a plain <input> or <textarea> whose text may hold code, math or links.
 Away from the field the author sees the text the way learners will; clicking
 it (or tabbing to it) brings back what they typed, with buttons to format the
 selection. Text without formatting is just the field.

 The field stays mounted and in the tab order while its rendered text covers
 it, so labels, refs and focus() keep working.
*/

type Field = HTMLInputElement | HTMLTextAreaElement

const FORMATS: { format: RichFormat; icon: typeof Code }[] = [
  { format: 'code', icon: Code },
  { format: 'math', icon: Sigma },
  { format: 'link', icon: LinkSimple },
]

function applyFormat(field: Field, format: RichFormat) {
  const multiline = field.tagName === 'TEXTAREA' && field.dataset.singleLine === undefined
  const edit = formatSelection(field.value, field.selectionStart ?? 0, field.selectionEnd ?? 0, format, multiline)
  field.focus()
  field.setSelectionRange(edit.from, edit.to)
  // Goes through the browser's own input pipeline: React sees a normal change
  // event and Ctrl+Z takes it back.
  document.execCommand('insertText', false, edit.insert)
  field.setSelectionRange(edit.select[0], edit.select[1])
}

export default function RichTextField({
  text,
  children,
  className,
  textClassName,
  bareUrls = true,
  dir,
}: {
  text: string | null | undefined
  /** The field itself. */
  children: React.ReactNode
  className?: string
  /** Type and spacing of the rendered text: the same as the field's. */
  textClassName?: string
  /** See RichText: false for the answers of a quiz. */
  bareUrls?: boolean
  /** The field's own `dir`, for its rendered text. */
  dir?: 'auto'
}) {
  const { t } = useTranslation()
  const box = React.useRef<HTMLDivElement>(null)
  const [editing, setEditing] = React.useState(false)
  const source = String(text ?? '')
  const rendered = !editing && hasRichText(source, bareUrls)
  const field = () => box.current?.querySelector<Field>('textarea, input') ?? null

  // The rendered text is rarely as tall as the field, so going back to it moves
  // the page. When a click elsewhere took the focus, that waits until the click
  // is over: a button that moves between press and release is never clicked.
  const pressed = React.useRef(false)
  React.useEffect(() => {
    if (!editing) return
    const press = () => {
      pressed.current = true
    }
    const release = () => {
      pressed.current = false
      setTimeout(() => {
        if (!box.current?.contains(document.activeElement)) setEditing(false)
      })
    }
    window.addEventListener('mousedown', press, true)
    window.addEventListener('mouseup', release, true)
    window.addEventListener('dragend', release, true)
    return () => {
      window.removeEventListener('mousedown', press, true)
      window.removeEventListener('mouseup', release, true)
      window.removeEventListener('dragend', release, true)
      pressed.current = false
    }
  }, [editing])

  return (
    <div
      ref={box}
      className={cn('relative min-w-0', className)}
      onFocus={() => setEditing(true)}
      onBlur={() => {
        if (!pressed.current) setEditing(false)
      }}
    >
      <div className={rendered ? 'pointer-events-none absolute inset-0 overflow-hidden opacity-0' : undefined}>
        {children}
      </div>
      {rendered && (
        <div
          aria-hidden="true"
          data-rich-text-rendered=""
          dir={dir}
          className={cn('cursor-text', textClassName)}
          onMouseDown={(e) => {
            // Keep the browser (and an editor around us) from moving focus elsewhere.
            e.preventDefault()
            e.stopPropagation()
            const el = field()
            el?.focus()
            el?.setSelectionRange(el.value.length, el.value.length)
          }}
        >
          <RichText text={source} bareUrls={bareUrls} preview className="pointer-events-none" />
        </div>
      )}
      {editing && (
        <div
          className="absolute bottom-full end-0 z-20 mb-1 flex gap-0.5 rounded-lg bg-white p-0.5 shadow-md ring-1 ring-black/5"
          // The selection to format must survive the click.
          onMouseDown={(e) => e.preventDefault()}
        >
          {FORMATS.map(({ format, icon: Icon }) => (
            <button
              key={format}
              type="button"
              // Not a tab stop: Tab goes on to the next field, and the same
              // marks can be typed.
              tabIndex={-1}
              title={t(`rich_text.${format}`)}
              aria-label={t(`rich_text.${format}`)}
              onClick={() => {
                const el = field()
                if (el) applyFormat(el, format)
              }}
              className="flex h-6 w-7 items-center justify-center rounded-md text-neutral-500 transition-colors hover:bg-neutral-100 hover:text-neutral-900"
            >
              <Icon size={14} weight="bold" />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
