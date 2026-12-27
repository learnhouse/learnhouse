'use client'

import React, { useDeferredValue, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Airplane, Clock, Flag, ForkKnife, Heart, Lightbulb, MagnifyingGlass, PawPrint, Smiley, SoccerBall, Trash } from '@phosphor-icons/react'
import { Popover, PopoverContent, PopoverTrigger } from '@components/ui/popover'
import {
  type Emoji,
  type EmojiGroup,
  type EmojiGroupId,
  TONES,
  loadEmojis,
  recentEmojis,
  rememberEmoji,
  saveTone,
  savedTone,
  searchEmojis,
  withTone,
} from '@/lib/emoji/emoji'

// The one emoji picker of the app: a search field, a grid, and a row of groups.
// Typing filters, arrows move, Enter picks. Only the rows in view are drawn, so
// it opens and scrolls without a hitch.

const COLUMNS = 8
const CELL = 36
const LABEL = 28
const VIEW = 260

const GROUPS: Record<EmojiGroupId, { Icon: React.ElementType; label: string }> = {
  recent: { Icon: Clock, label: 'Recent' },
  people: { Icon: Smiley, label: 'Smileys and people' },
  nature: { Icon: PawPrint, label: 'Nature' },
  foods: { Icon: ForkKnife, label: 'Food' },
  activity: { Icon: SoccerBall, label: 'Activities' },
  places: { Icon: Airplane, label: 'Travel' },
  objects: { Icon: Lightbulb, label: 'Objects' },
  symbols: { Icon: Heart, label: 'Symbols' },
  flags: { Icon: Flag, label: 'Flags' },
}

type Row = { top: number; label: EmojiGroupId } | { top: number; label?: undefined; start: number; emojis: Emoji[] }

// Where everything sits, from the groups' sizes alone.
function arrange(groups: EmojiGroup[], labels: boolean) {
  const rows: Row[] = []
  const flat: Emoji[] = []
  const tops: { id: EmojiGroupId; top: number }[] = []
  // Search results have no label above them: a little air instead.
  let top = labels ? 0 : 6
  for (const { id, emojis } of groups) {
    if (!emojis.length) continue
    tops.push({ id, top })
    if (labels) {
      rows.push({ top, label: id })
      top += LABEL
    }
    for (let i = 0; i < emojis.length; i += COLUMNS) {
      const line = emojis.slice(i, i + COLUMNS)
      rows.push({ top, start: flat.length, emojis: line })
      flat.push(...line)
      top += CELL
    }
  }
  return { rows, flat, tops, height: top }
}

type EmojiPickerProps = {
  onPick: (emoji: string) => void
  /** Shows a button that takes the current emoji away. */
  onRemove?: () => void
  autoFocus?: boolean
}

// On touch the keyboard would cover half the emojis: search waits for a tap.
const hasMouse = () => window.matchMedia('(pointer: fine)').matches

export function EmojiPicker(props: EmojiPickerProps) {
  const { t } = useTranslation()
  const [all, setAll] = useState<EmojiGroup[] | null>(null)
  const [failed, setFailed] = useState(false)
  // Plain state rather than use(): the public React package still runs on 18.
  useEffect(() => {
    if (failed) return
    let open = true
    loadEmojis().then(
      (groups) => open && setAll(groups),
      () => open && setFailed(true)
    )
    return () => {
      open = false
    }
  }, [failed])
  return (
    // Same size while the list downloads: the panel never jumps.
    <div className="w-[304px] max-w-full" style={{ height: VIEW + 92 }} data-testid="emoji-picker">
      {all && <Picker {...props} all={all} />}
      {failed && (
        <div className="flex h-full items-center justify-center">
          <button
            type="button"
            onClick={() => setFailed(false)}
            className="h-9 rounded-xl px-4 text-[13px] font-medium text-neutral-600 transition-colors hover:bg-neutral-100 hover:text-neutral-900"
          >
            {t('common.retry')}
          </button>
        </div>
      )}
    </div>
  )
}

function Picker({ all, onPick, onRemove, autoFocus = true }: EmojiPickerProps & { all: EmojiGroup[] }) {
  const { t, i18n } = useTranslation()
  const id = useId()
  const scroller = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState('')
  const [tone, setTone] = useState(savedTone)
  const [choosingTone, setChoosingTone] = useState(false)
  const [active, setActive] = useState(-1)
  const [scrollTop, setScrollTop] = useState(0)
  // As they were on opening: picking doesn't move the grid under the pointer.
  const [recent] = useState(recentEmojis)

  const search = useDeferredValue(query.trim())
  const { rows, flat, tops, height } = useMemo(() => {
    if (search) return arrange([{ id: 'people', emojis: searchEmojis(all, search) }], false)
    const byChar = new Map(all.flatMap((g) => g.emojis).map((e) => [e.char, e]))
    const lately = recent.map((c) => byChar.get(c)).filter((e): e is Emoji => !!e)
    return arrange([{ id: 'recent', emojis: lately }, ...all], true)
  }, [all, recent, search])

  useEffect(() => {
    if (autoFocus && hasMouse()) input.current?.focus({ preventScroll: true })
  }, [autoFocus])

  // Enter picks the best match, so it is marked as soon as there is one.
  const marked = active >= 0 && active < flat.length ? active : search && flat.length ? 0 : -1
  const section = tops.findLast((s) => s.top <= scrollTop + 8)?.id
  const inView = rows.filter((r) => r.top > scrollTop - CELL * 4 && r.top < scrollTop + VIEW + CELL * 4)

  const pick = (emoji: Emoji) => {
    rememberEmoji(emoji.char)
    onPick(withTone(emoji, tone))
  }

  const type = (value: string) => {
    setQuery(value)
    setActive(-1)
    scroller.current?.scrollTo({ top: 0, behavior: 'instant' })
    setScrollTop(0)
  }

  const goTo = (top: number) => {
    const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    scroller.current?.scrollTo({ top, behavior: calm ? 'auto' : 'smooth' })
  }

  // Up and down keep the column, across groups of any length.
  const move = (by: 'next' | 'previous' | 'down' | 'up') => {
    let next = marked
    if (marked < 0) next = 0
    else if (by === 'next') next = Math.min(marked + 1, flat.length - 1)
    else if (by === 'previous') next = Math.max(marked - 1, 0)
    else {
      const lines = rows.filter((r) => r.label === undefined)
      const at = lines.findLastIndex((r) => r.start <= marked)
      const line = lines[at + (by === 'down' ? 1 : -1)]
      if (!line) return
      next = line.start + Math.min(marked - lines[at].start, line.emojis.length - 1)
    }
    setActive(next)
    const row = rows.findLast((r) => r.label === undefined && r.start <= next)
    const box = scroller.current
    if (!row || !box) return
    if (row.top < box.scrollTop + LABEL) box.scrollTop = Math.max(0, row.top - LABEL)
    else if (row.top + CELL > box.scrollTop + VIEW) box.scrollTop = row.top + CELL - VIEW
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.nativeEvent.isComposing) return
    const rtl = i18n.dir() === 'rtl'
    const moves = {
      ArrowDown: 'down',
      ArrowUp: 'up',
      ArrowRight: rtl ? 'previous' : 'next',
      ArrowLeft: rtl ? 'next' : 'previous',
    } as const
    const by = moves[e.key as keyof typeof moves]
    // Sideways arrows belong to the text until a first emoji is marked.
    if (by && !(marked < 0 && (by === 'next' || by === 'previous'))) {
      e.preventDefault()
      move(by)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      e.stopPropagation()
      if (marked >= 0) pick(flat[marked])
    }
  }

  const bar = 'flex size-7 items-center justify-center rounded-lg transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20'

  return (
    <div className="flex h-full animate-in flex-col fade-in-0 duration-150">
      <div className="flex h-12 shrink-0 items-center gap-1 pe-2 ps-3.5">
        <MagnifyingGlass size={15} className="shrink-0 text-neutral-400" />
        <input
          ref={input}
          type="text"
          role="combobox"
          aria-expanded
          aria-controls={`${id}-grid`}
          aria-activedescendant={marked >= 0 ? `${id}-${marked}` : undefined}
          aria-label={t('emoji_picker.search', 'Search emojis')}
          placeholder={t('emoji_picker.search', 'Search emojis')}
          autoComplete="off"
          spellCheck={false}
          value={query}
          onChange={(e) => type(e.target.value)}
          onKeyDown={onKeyDown}
          className="h-9 min-w-0 flex-1 bg-transparent px-1.5 text-sm text-neutral-900 outline-hidden placeholder:text-neutral-400"
        />
        <button
          type="button"
          aria-label={t('emoji_picker.tone', 'Skin tone')}
          title={t('emoji_picker.tone', 'Skin tone')}
          aria-expanded={choosingTone}
          onClick={() => setChoosingTone(!choosingTone)}
          className={`${bar} text-[15px] leading-none hover:bg-neutral-100 ${choosingTone ? 'bg-neutral-100' : ''}`}
        >
          <span aria-hidden="true">{`✋${tone}`}</span>
        </button>
        {onRemove && (
          <button
            type="button"
            data-testid="emoji-remove"
            aria-label={t('emoji_picker.remove', 'Remove emoji')}
            title={t('emoji_picker.remove', 'Remove emoji')}
            onClick={onRemove}
            className={`${bar} text-neutral-400 hover:bg-rose-50 hover:text-rose-600`}
          >
            <Trash size={15} />
          </button>
        )}
      </div>

      <div
        ref={scroller}
        id={`${id}-grid`}
        role="listbox"
        aria-label={t('emoji_picker.title', 'Emojis')}
        onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
        // Inside a dialog, the page lock would swallow the wheel.
        onWheel={(e) => e.stopPropagation()}
        onTouchMove={(e) => e.stopPropagation()}
        className="relative overflow-y-auto overscroll-contain border-y border-neutral-100 [scrollbar-width:none]"
        style={{ height: VIEW }}
      >
        {flat.length === 0 && (
          <p className="flex h-full items-center justify-center text-[13px] text-neutral-400">
            {t('emoji_picker.none', 'No emoji found')}
          </p>
        )}
        <div style={{ height }} role="presentation">
          {inView.map((row) =>
            row.label !== undefined ? (
              <div
                key={row.label}
                role="presentation"
                className="absolute inset-x-0 flex items-end px-3.5 pb-1 text-[11px] font-medium text-neutral-400"
                style={{ top: row.top, height: LABEL }}
              >
                {t(`emoji_picker.${row.label}`, GROUPS[row.label].label)}
              </div>
            ) : (
              <div key={`${row.start}-${row.emojis[0].char}`} role="presentation" className="absolute inset-x-2 flex" style={{ top: row.top, height: CELL }}>
                {row.emojis.map((emoji, i) => {
                  const index = row.start + i
                  return (
                    <button
                      key={index}
                      id={`${id}-${index}`}
                      type="button"
                      role="option"
                      tabIndex={-1}
                      aria-selected={index === marked}
                      aria-label={emoji.name}
                      title={emoji.name}
                      // The search field keeps the focus, and the keyboard its place.
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => pick(emoji)}
                      className={`group/e flex size-9 shrink-0 items-center justify-center rounded-[10px] text-[21px] leading-none transition-colors duration-100 hover:bg-neutral-100 ${
                        index === marked ? 'bg-neutral-100' : ''
                      }`}
                    >
                      <span aria-hidden="true" className="transition-transform duration-150 ease-out group-hover/e:scale-[1.14] group-active/e:scale-95 motion-reduce:transform-none">
                        {withTone(emoji, tone)}
                      </span>
                    </button>
                  )
                })}
              </div>
            )
          )}
        </div>
      </div>

      <div className="flex h-11 shrink-0 items-center justify-between px-2.5">
        {choosingTone
          ? TONES.map((value) => (
              <button
                key={value || 'none'}
                type="button"
                aria-pressed={value === tone}
                aria-label={`${t('emoji_picker.tone', 'Skin tone')} ${TONES.indexOf(value) + 1}`}
                onClick={() => {
                  setTone(value)
                  saveTone(value)
                  setChoosingTone(false)
                }}
                className={`flex size-9 items-center justify-center rounded-[10px] text-xl leading-none transition-colors hover:bg-neutral-100 ${value === tone ? 'bg-neutral-100' : ''}`}
              >
                <span aria-hidden="true">{`✋${value}`}</span>
              </button>
            ))
          : (search ? arrange(all, true).tops : tops).map(({ id: group, top }) => {
              const { Icon, label } = GROUPS[group]
              const here = !search && section === group
              return (
                <button
                  key={group}
                  type="button"
                  aria-label={t(`emoji_picker.${group}`, label)}
                  title={t(`emoji_picker.${group}`, label)}
                  aria-current={here || undefined}
                  onClick={() => {
                    if (query) {
                      setQuery('')
                      setActive(-1)
                    }
                    requestAnimationFrame(() => goTo(top))
                  }}
                  className={`${bar} ${here ? 'bg-neutral-100 text-neutral-900' : 'text-neutral-400 hover:text-neutral-700'}`}
                >
                  <Icon size={16} weight={here ? 'fill' : 'regular'} />
                </button>
              )
            })}
      </div>
    </div>
  )
}

/** The picker behind a button. Closes once an emoji is picked. */
export function EmojiPickerPopover({
  children,
  onPick,
  onRemove,
  open,
  onOpenChange,
  onCloseAutoFocus,
  side = 'bottom',
  align = 'start',
}: {
  children: React.ReactElement<any>
  onPick: (emoji: string) => void
  onRemove?: () => void
  open?: boolean
  onOpenChange?: (open: boolean) => void
  /** Prevent the default to send the focus elsewhere than the button. */
  onCloseAutoFocus?: (event: Event) => void
  side?: 'top' | 'bottom' | 'left' | 'right'
  align?: 'start' | 'center' | 'end'
}) {
  const [ownOpen, setOwnOpen] = useState(false)
  const setOpen = (next: boolean) => {
    setOwnOpen(next)
    onOpenChange?.(next)
  }
  return (
    <Popover open={open ?? ownOpen} onOpenChange={setOpen}>
      {/* The list starts downloading on the way to the button. */}
      <PopoverTrigger asChild onPointerEnter={() => void loadEmojis().catch(() => {})}>
        {children}
      </PopoverTrigger>
      <PopoverContent
        side={side}
        align={align}
        sideOffset={6}
        collisionPadding={8}
        // The search field, or the panel until there is one. Inside a dialog
        // this is the moment focus may leave the dialog.
        onOpenAutoFocus={(e) => {
          e.preventDefault()
          const panel = e.currentTarget as HTMLElement
          const field = hasMouse() ? panel.querySelector('input') : null
          ;(field ?? panel).focus({ preventScroll: true })
        }}
        onCloseAutoFocus={onCloseAutoFocus}
        className="w-auto overflow-hidden rounded-2xl border-0 bg-white p-0 shadow-[0_0_0_1px_rgba(0,0,0,0.05),0_12px_32px_-10px_rgba(0,0,0,0.16)]"
      >
        <EmojiPicker
          onPick={(emoji) => {
            onPick(emoji)
            setOpen(false)
          }}
          onRemove={
            onRemove &&
            (() => {
              onRemove()
              setOpen(false)
            })
          }
        />
      </PopoverContent>
    </Popover>
  )
}
