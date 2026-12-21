import React from 'react'

// The emoji of a chapter or an activity lives in `extra_metadata.emoji` (no
// column of its own). Anything that isn't a short string is ignored, so odd
// data never renders.
export function getItemEmoji(item: any): string {
  const value = item?.extra_metadata?.emoji
  return typeof value === 'string' && value.trim() && value.length <= 16 ? value.trim() : ''
}

// The emoji before a chapter or lesson name, sized by the surrounding text.
// Decorative: hidden from screen readers so the name reads on its own. Renders
// `fallback` (nothing by default) when the item has no emoji, for places where
// the emoji takes the spot of a type icon.
export function ItemEmoji({
  item,
  emoji,
  className = 'me-[0.35em]',
  fallback = null,
}: {
  item?: any
  emoji?: string
  className?: string
  fallback?: React.ReactNode
}) {
  const value = emoji ?? getItemEmoji(item)
  if (!value) return <>{fallback}</>
  return (
    <span aria-hidden="true" className={`inline-block shrink-0 leading-none ${className}`}>
      {value}
    </span>
  )
}

export const getChapterEmoji = getItemEmoji

export function ChapterEmoji({ chapter, emoji, className = '' }: { chapter?: any; emoji?: string; className?: string }) {
  return <ItemEmoji item={chapter} emoji={emoji} className={`me-[0.35em] ${className}`} />
}

export default ChapterEmoji
