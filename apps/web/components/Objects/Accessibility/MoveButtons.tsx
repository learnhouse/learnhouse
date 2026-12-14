'use client'
import React from 'react'
import { CaretDown, CaretLeft, CaretRight, CaretUp } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import { announce } from '@/lib/a11y/announce'
import { cn } from '@/lib/utils'

type MoveButtonsProps = {
  /** What is being moved, read out with the button ("Move Week 1 up"). */
  name: string
  index: number
  total: number
  onMove: (_to: number) => void
  /** Tells lists apart when several are on the page (one per chapter…). */
  list: string
  /** Grids read sideways: arrows point to the previous and next place. */
  horizontal?: boolean
  disabled?: boolean
  className?: string
}

// The move in progress. React may re-create or re-insert the moved row, which
// drops the focus, so the button now in the new place takes it back. A move
// that never lands (a refused save) must not steal the focus later.
const PENDING_MS = 1000
let pending: { list: string; index: number; direction: 'back' | 'forward'; at: number } | null = null

/**
 * Move an item without dragging: one click, tap or key press per step. Goes
 * next to every drag handle (WCAG 2.5.7), each button at least 24px (2.5.8).
 */
export default function MoveButtons({ name, index, total, onMove, list, horizontal, disabled, className }: MoveButtonsProps) {
  const { t } = useTranslation()
  const back = React.useRef<HTMLButtonElement>(null)
  const forward = React.useRef<HTMLButtonElement>(null)

  React.useEffect(() => {
    if (!pending || pending.list !== list || pending.index !== index) return
    const target = pending.direction === 'back' ? back.current : forward.current
    const late = Date.now() - pending.at > PENDING_MS
    pending = null
    if (!late) target?.focus()
  })

  if (total < 2) return null

  const press = (direction: 'back' | 'forward') => (e: React.MouseEvent) => {
    e.stopPropagation()
    const to = direction === 'back' ? index - 1 : index + 1
    if (disabled || to < 0 || to >= total) return
    pending = { list, index: to, direction, at: Date.now() }
    onMove(to)
    announce(t('accessibility.moved_to_position', { name, position: to + 1, total }))
  }

  // aria-disabled keeps the button focusable, so the focus is not lost when
  // the item reaches the end of the list.
  const button = (direction: 'back' | 'forward', off: boolean) => {
    const label = t(
      horizontal
        ? direction === 'back' ? 'accessibility.move_item_earlier' : 'accessibility.move_item_later'
        : direction === 'back' ? 'accessibility.move_item_up' : 'accessibility.move_item_down',
      { name }
    )
    const Icon = horizontal ? (direction === 'back' ? CaretLeft : CaretRight) : direction === 'back' ? CaretUp : CaretDown
    return (
      <button
        ref={direction === 'back' ? back : forward}
        type="button"
        onClick={press(direction)}
        // A press here is never the start of a drag of the row around it.
        onMouseDown={(e) => e.stopPropagation()}
        aria-disabled={off || undefined}
        aria-label={label}
        title={label}
        className={cn(
          'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-neutral-500 transition-colors',
          off ? 'cursor-default opacity-35' : 'hover:bg-neutral-100 hover:text-neutral-900'
        )}
      >
        <Icon size={12} weight="bold" className={horizontal ? 'rtl:-scale-x-100' : undefined} />
      </button>
    )
  }

  return (
    <span className={cn('inline-flex shrink-0 items-center', className)}>
      {button('back', !!disabled || index === 0)}
      {button('forward', !!disabled || index === total - 1)}
    </span>
  )
}
