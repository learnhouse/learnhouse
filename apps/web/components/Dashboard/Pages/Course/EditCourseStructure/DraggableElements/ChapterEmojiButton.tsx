'use client'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Hexagon, Smiley } from '@phosphor-icons/react'
import { EmojiPickerPopover } from '@components/ui/emoji-picker'

const TILES = {
  // Emoji draw a little larger than their font size: about half the tile keeps
  // the same space around every one of them.
  sm: 'w-7 h-7 rounded-lg text-[13px]',
  row: 'w-[34px] h-[34px] rounded-[10px] text-[15px]',
  md: 'w-10 h-10 rounded-xl text-[17px]',
  lg: 'w-11 h-11 rounded-xl text-[19px]',
}

// The icon tile of a chapter or a lesson: shows its emoji, or `icon` (a neutral
// hexagon for chapters, the type icon for lessons) that turns into an "add
// emoji" smiley on hover. Clicking opens the emoji picker.
export function ItemEmojiButton({
  emoji,
  onChange,
  size = 'md',
  disabled,
  icon: Icon,
}: {
  emoji: string
  onChange: (emoji: string) => void
  size?: keyof typeof TILES
  disabled?: boolean
  icon?: React.ElementType
}) {
  const { t } = useTranslation()
  const restingIcon = 'group-hover/emoji:hidden group-focus-visible/emoji:hidden'

  return (
    <EmojiPickerPopover onPick={onChange} onRemove={emoji ? () => onChange('') : undefined}>
        <button
          type="button"
          disabled={disabled}
          aria-label={emoji ? t('dashboard.courses.editor.chapter_emoji.change') : t('dashboard.courses.editor.chapter_emoji.add')}
          title={emoji ? t('dashboard.courses.editor.chapter_emoji.change') : t('dashboard.courses.editor.chapter_emoji.add')}
          // Keep the card or row from starting a drag on this tile.
          onMouseDown={(e) => e.stopPropagation()}
          className={`group/emoji ${TILES[size]} shrink-0 flex items-center justify-center leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20 ${
            emoji
              ? 'lh-key'
              : 'bg-neutral-100 text-neutral-600 hover:bg-neutral-200/70 hover:text-neutral-800'
          }`}
        >
          {emoji ? (
            <span aria-hidden="true">{emoji}</span>
          ) : (
            <>
              {Icon ? <Icon size={16} className={restingIcon} /> : <Hexagon weight="bold" size={16} className={restingIcon} />}
              <Smiley size={17} className="hidden group-hover/emoji:block group-focus-visible/emoji:block" />
            </>
          )}
        </button>
    </EmojiPickerPopover>
  )
}

export const ChapterEmojiButton = ItemEmojiButton
