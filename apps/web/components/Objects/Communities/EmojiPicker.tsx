'use client'
import React from 'react'
import { Smiley } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import { EmojiPickerPopover } from '@components/ui/emoji-picker'

interface EmojiPickerProps {
  value: string | null
  onChange: (emoji: string | null) => void
  triggerClassName: string
}

// The emoji in front of a discussion's title.
export function EmojiPicker({ value, onChange, triggerClassName }: EmojiPickerProps) {
  const { t } = useTranslation()
  return (
    <EmojiPickerPopover onPick={onChange} onRemove={value ? () => onChange(null) : undefined}>
      <button type="button" aria-label={t('emoji_picker.title', 'Emojis')} className={triggerClassName}>
        {value ? <span className="text-lg leading-none">{value}</span> : <Smiley size={17} className="text-neutral-400" />}
      </button>
    </EmojiPickerPopover>
  )
}

export default EmojiPicker
