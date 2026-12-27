import { describe, expect, test } from 'bun:test'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import data from '../lib/emoji/emojis.json'
import { MAX_RECENT, TONES, decode, recentEmojis, rememberEmoji, searchEmojis, withTone } from '../lib/emoji/emoji.ts'

const root = join(import.meta.dir, '..')
const groups = decode(data)
const find = (char) => groups.flatMap((g) => g.emojis).find((e) => e.char === char)
const chars = (q) => searchEmojis(groups, q).map((e) => e.char)

describe('emoji list', () => {
  test('eight groups, every emoji once', () => {
    expect(groups.map((g) => g.id)).toEqual(['people', 'nature', 'foods', 'activity', 'places', 'objects', 'symbols', 'flags'])
    const all = groups.flatMap((g) => g.emojis.map((e) => e.char))
    expect(all.length).toBeGreaterThan(1800)
    expect(new Set(all).size).toBe(all.length)
  })

  test('best match first', () => {
    expect(chars('rocket')[0]).toBe('🚀')
    expect(chars('pizza')[0]).toBe('🍕')
    expect(chars('waving hand')).toContain('👋')
    expect(chars('goodbye')).toContain('👋')
    expect(chars('🎯')).toEqual(['🎯'])
    expect(chars('zzzzzz')).toEqual([])
    expect(chars('  ')).toEqual([])
  })

  test('tones only where an emoji takes one', () => {
    expect(withTone(find('👋'), TONES[3])).toBe('👋🏽')
    expect(withTone(find('✌️'), TONES[1])).toBe('✌🏻')
    expect(withTone(find('👩‍🚀'), TONES[5])).toBe('👩🏿‍🚀')
    expect(withTone(find('🚀'), TONES[3])).toBe('🚀')
    expect(withTone(find('👋'), '')).toBe('👋')
  })

  test('the last ones used come first, once each', () => {
    const store = new Map()
    globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) }
    for (const c of ['🚀', '🍕', '🚀']) rememberEmoji(c)
    expect(recentEmojis()).toEqual(['🚀', '🍕'])
    for (const e of groups[1].emojis.slice(0, 30)) rememberEmoji(e.char)
    expect(recentEmojis().length).toBe(MAX_RECENT)
  })

  test('one picker for the whole app', () => {
    const offenders = ['app', 'components', 'lib'].flatMap((dir) =>
      readdirSync(join(root, dir), { recursive: true })
        .filter((f) => /\.tsx?$/.test(f) && readFileSync(join(root, dir, f), 'utf8').includes("'@emoji-mart/"))
    )
    expect(offenders).toEqual([])
  })
})
