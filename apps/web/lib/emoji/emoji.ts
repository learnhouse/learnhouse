// The emoji list behind components/ui/emoji-picker.tsx: loading, search, skin
// tones and the ones used lately. The list itself (emojis.json) is written by
// scripts/build-emoji.mjs and only downloaded when a picker is about to open.

export type Emoji = { char: string; name: string; words: string; tone: boolean; version: number }
export type EmojiGroupId = 'recent' | 'people' | 'nature' | 'foods' | 'activity' | 'places' | 'objects' | 'symbols' | 'flags'
export type EmojiGroup = { id: EmojiGroupId; emojis: Emoji[] }

export const TONES = ['', '\u{1F3FB}', '\u{1F3FC}', '\u{1F3FD}', '\u{1F3FE}', '\u{1F3FF}']

type Row = [string, string, string, number?, number?]
let loading: Promise<EmojiGroup[]> | null = null

/** The emojis this device can draw. One promise for everyone who asks. */
export function loadEmojis(): Promise<EmojiGroup[]> {
  loading ??= import('./emojis.json').then(
    (m) => drawable(decode(m.default as unknown as { id: EmojiGroupId; emojis: Row[] }[])),
    (error) => {
      // Offline for a moment: the next open tries again.
      loading = null
      throw error
    }
  )
  return loading
}

export function decode(groups: { id: EmojiGroupId; emojis: Row[] }[]): EmojiGroup[] {
  return groups.map(({ id, emojis }) => ({
    id,
    emojis: emojis.map(([char, name, words, tone, version]) => ({ char, name, words, tone: !!tone, version: version ?? 0 })),
  }))
}

export function withTone(emoji: Emoji, tone: string): string {
  if (!tone || !emoji.tone) return emoji.char
  const [first, ...rest] = [...emoji.char]
  return [first, tone, ...rest].join('').replace(`${tone}\uFE0F`, tone)
}

/** Best match first: the name, then a word of it, then the other words. */
export function searchEmojis(groups: EmojiGroup[], query: string): Emoji[] {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean)
  if (!terms.length) return []
  const typed = query.trim()
  const found: { emoji: Emoji; rank: number }[] = []
  for (const { emojis } of groups) {
    for (const emoji of emojis) {
      if (emoji.char === typed) return [emoji]
      const nameWords = emoji.name.split(/[^\p{L}\p{N}]+/u)
      const others = emoji.words.split(' ')
      let rank = 0
      for (const term of terms) {
        const score = emoji.name === term ? 0
          : emoji.name.startsWith(term) ? 1
          : nameWords.some((w) => w.startsWith(term)) ? 2
          : others.includes(term) ? 3
          : others.some((w) => w.startsWith(term)) ? 4
          : -1
        if (score < 0) {
          rank = -1
          break
        }
        rank += score
      }
      if (rank >= 0) found.push({ emoji, rank })
    }
  }
  // Array.sort keeps the usual order between equal matches.
  return found.sort((a, b) => a.rank - b.rank).map((f) => f.emoji)
}

// ── What this device can draw ──────────────────────────────────────────────

// One emoji from each recent release. An older system draws a grey box for a
// newer one, so releases it doesn't know are left out.
const RELEASES: [number, string][] = [[15, '🫨'], [14, '🫠'], [13.1, '😵‍💫'], [13, '🥲'], [12.1, '🧑‍🦰'], [12, '🥱']]
const isCountryFlag = (char: string) => /^[\u{1F1E6}-\u{1F1FF}]{2}$/u.test(char)

function drawable(groups: EmojiGroup[]): EmojiGroup[] {
  const canDraw = painter()
  if (!canDraw) return groups
  const newest = RELEASES.find(([, char]) => canDraw(char))?.[0] ?? 11
  // Windows has no country flags: it writes the two letters instead.
  const flags = canDraw('🇨🇦')
  return groups.map((g) => ({
    ...g,
    emojis: g.emojis.filter((e) => e.version <= newest && (flags || !isCountryFlag(e.char))),
  }))
}

// A real emoji keeps its own colors whatever the ink; a letter or a box doesn't.
function painter(): ((char: string) => boolean) | null {
  if (typeof document === 'undefined') return null
  const size = 24
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = size
  const ctx = canvas.getContext?.('2d', { willReadFrequently: true })
  if (!ctx) return null
  ctx.font = '16px "Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif'
  ctx.textBaseline = 'top'
  const ink = (char: string, color: string) => {
    ctx.clearRect(0, 0, size, size)
    ctx.fillStyle = color
    ctx.fillText(char, 2, 4)
    return ctx.getImageData(0, 0, size, size).data
  }
  return (char) => {
    const red = ink(char, '#f00')
    const blue = ink(char, '#00f')
    let drawn = false
    for (let i = 0; i < red.length; i += 4) {
      if (!red[i + 3]) continue
      drawn = true
      if (red[i] !== blue[i] || red[i + 2] !== blue[i + 2]) return false
    }
    return drawn
  }
}

// ── Remembered in this browser ─────────────────────────────────────────────

const RECENT_KEY = 'lh_emoji_recent'
const TONE_KEY = 'lh_emoji_tone'
export const MAX_RECENT = 16

function read(key: string): string {
  try {
    return localStorage.getItem(key) ?? ''
  } catch {
    return ''
  }
}

function write(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* private window: nothing to remember */
  }
}

/** Without tones: a recent hand follows the tone chosen now. */
export const recentEmojis = (): string[] => read(RECENT_KEY).split(' ').filter(Boolean).slice(0, MAX_RECENT)

export function rememberEmoji(char: string) {
  write(RECENT_KEY, [char, ...recentEmojis().filter((c) => c !== char)].slice(0, MAX_RECENT).join(' '))
}

export const savedTone = (): string => {
  const tone = read(TONE_KEY)
  return TONES.includes(tone) ? tone : ''
}
export const saveTone = (tone: string) => write(TONE_KEY, tone)
