// Writes lib/emoji/emojis.json, the list behind the emoji picker, from
// @emoji-mart/data (MIT). Run after bumping that package:
//   bun scripts/build-emoji.mjs
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const root = join(import.meta.dirname, '..')
const data = JSON.parse(readFileSync(join(root, 'node_modules/@emoji-mart/data/sets/15/native.json'), 'utf8'))
const TONES = ['\u{1F3FB}', '\u{1F3FC}', '\u{1F3FD}', '\u{1F3FE}', '\u{1F3FF}']

// Skin tones go right after the first character (lib/emoji/emoji.ts withTone).
// The few couples that need one tone per person stay without.
const takesTone = ({ skins }) =>
  skins.length > 5 &&
  TONES.every((tone, i) => {
    const [first, ...rest] = [...skins[0].native]
    return [first, tone, ...rest].join('').replace(`${tone}\uFE0F`, tone) === skins[i + 1].native
  })

const groups = data.categories.map(({ id, emojis }) => ({
  id,
  emojis: emojis.map((key) => {
    const e = data.emojis[key]
    const name = e.name.toLowerCase()
    const known = new Set(name.split(/[^a-z0-9]+/))
    const words = [...new Set([...key.split(/[^a-z0-9]+/i), ...e.keywords].map((w) => w.toLowerCase()))].filter((w) => w && !known.has(w))
    // [emoji, name, other words, takes a skin tone, version when recent]
    const row = [e.skins[0].native, name, words.join(' '), takesTone(e) ? 1 : 0, e.version >= 12 ? e.version : 0]
    while (row.length > 3 && !row.at(-1)) row.pop()
    return row
  }),
}))

writeFileSync(join(root, 'lib/emoji/emojis.json'), `${JSON.stringify(groups).replaceAll('],[', '],\n[')}\n`)
console.log(`${groups.reduce((n, g) => n + g.emojis.length, 0)} emojis`)
