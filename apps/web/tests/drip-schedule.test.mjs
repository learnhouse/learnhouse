import { describe, expect, test } from 'bun:test'

import {
  DEFAULT_DRIP_RULE,
  MAX_DELAY_DAYS,
  buildIcs,
  everyInterval,
  fromLocalInput,
  maxPace,
  normalizeRule,
  paceStep,
  planKind,
  planRules,
  releaseDate,
  rulesFor,
  timeUntil,
  toLocalInput,
  withWaiting,
  withoutEmptyDates,
} from '../lib/drip.ts'

const DAY = 24 * 60 * 60 * 1000

describe('normalizeRule', () => {
  test('fills in the defaults', () => {
    expect(normalizeRule(null)).toEqual(DEFAULT_DRIP_RULE)
    expect(normalizeRule({ mode: 'delay', delay_days: 3 })).toEqual({
      ...DEFAULT_DRIP_RULE,
      mode: 'delay',
      delay_days: 3,
    })
  })
})

describe('maxPace', () => {
  test('every chapter keeps a day of its own', () => {
    for (const n of [2, 13, 40]) {
      for (const unit of ['days', 'weeks']) {
        const rules = everyInterval(Array.from({ length: n }, () => DEFAULT_DRIP_RULE), maxPace(n, unit), unit)
        expect(planKind(true, rules)).toBe('steady')
        expect(new Set(rules.map((r) => r.delay_days)).size).toBe(n)
      }
    }
    expect(maxPace(13, 'weeks')).toBe(43)
    expect(maxPace(2, 'days')).toBe(365)
  })
})

describe('rulesFor', () => {
  const row = (id, rule = {}) => ({ chapter_uuid: id, name: id.toUpperCase(), rule: { ...DEFAULT_DRIP_RULE, ...rule } })
  const named = (...ids) => ids.map((id) => ({ chapter_uuid: id, name: id.toUpperCase() }))
  const laid = (kind, ids, options) => {
    const rules = planRules(kind, ids.map(() => DEFAULT_DRIP_RULE), options)
    return ids.map((id, i) => row(id, rules[i]))
  }

  test('"as they finish" starts from the chapter that is first now', () => {
    const out = rulesFor(named('b', 'a', 'c'), laid('finish', ['a', 'b', 'c']), 'finish')
    expect(out.map((r) => [r.chapter_uuid, r.rule.require_previous])).toEqual([['b', false], ['a', true], ['c', true]])
  })

  test('a steady pace follows the new order, and takes in a new chapter', () => {
    const rows = laid('steady', ['a', 'b'], { every: 2, unit: 'weeks', wait: true })
    const out = rulesFor(named('b', 'a', 'c'), rows, 'steady')
    expect(out.map((r) => [r.chapter_uuid, r.rule.delay_days, r.rule.require_previous])).toEqual([['b', 0, false], ['a', 14, true], ['c', 28, true]])
  })

  test('a pace that still fits stays as it is, however long', () => {
    const rows = laid('steady', ['a', 'b'], { every: 104, unit: 'weeks' })
    expect(rulesFor(named('b', 'a'), rows, 'steady').map((r) => r.rule.delay_days)).toEqual([0, 728])
  })

  test('a pace that no longer fits gets the longest one that does', () => {
    const ids = Array.from({ length: 14 }, (_, i) => `c${i}`)
    const out = rulesFor(named(...ids), laid('steady', ids.slice(0, 12), { every: 47, unit: 'weeks' }), 'steady')
    expect(planKind(true, out.map((r) => r.rule))).toBe('steady')
  })

  test('rules set by hand go with their chapter, also when they look like a pace', () => {
    const rows = [row('a'), row('b', { mode: 'delay', delay_days: 5 })]
    expect(planKind(true, rows.map((r) => r.rule))).toBe('steady')
    for (const plan of ['each', null]) {
      const out = rulesFor(named('b', 'a'), rows, plan)
      expect(out.map((r) => [r.chapter_uuid, r.rule.delay_days])).toEqual([['b', 5], ['a', 0]])
    }
  })

  test('a chapter added by someone else keeps the rule they gave it', () => {
    const date = { mode: 'date', release_at: '2027-05-01T08:00:00Z' }
    const now = [...named('a', 'b'), { chapter_uuid: 'c', name: 'C', rule: date }]
    expect(rulesFor(now, [row('a'), row('b', { delay_days: 3, mode: 'delay' })], 'each')[2].rule).toEqual({ ...DEFAULT_DRIP_RULE, ...date })
  })

  test('a deleted chapter is dropped, also as a requirement', () => {
    const rows = [row('a'), row('b', { require_chapters: ['gone', 'a'] }), row('gone')]
    const out = rulesFor(named('a', 'b'), rows)
    expect(out.map((r) => r.chapter_uuid)).toEqual(['a', 'b'])
    expect(out[1].rule.require_chapters).toEqual(['a'])
  })
})

describe('everyInterval', () => {
  const rules = [0, 1, 2, 3].map(() => ({ ...DEFAULT_DRIP_RULE }))

  test('one chapter a week, first one right away', () => {
    const out = everyInterval(rules, 1, 'weeks')
    expect(out.map((r) => r.mode)).toEqual(['immediate', 'delay', 'delay', 'delay'])
    expect(out.map((r) => r.delay_days)).toEqual([0, 7, 14, 21])
  })

  test('keeps "require previous" and clears fixed dates', () => {
    const input = rules.map((r, i) => ({ ...r, require_previous: i === 2, mode: 'date', release_at: '2026-01-01T00:00:00Z' }))
    const out = everyInterval(input, 3, 'days')
    expect(out[2].require_previous).toBe(true)
    expect(out.every((r) => r.release_at === null)).toBe(true)
    expect(out.map((r) => r.delay_days)).toEqual([0, 3, 6, 9])
  })

  test('clamps bad input', () => {
    expect(everyInterval(rules, 0, 'days').map((r) => r.delay_days)).toEqual([0, 1, 2, 3])
    const many = Array.from({ length: 30 }, () => ({ ...DEFAULT_DRIP_RULE }))
    expect(Math.max(...everyInterval(many, 52, 'weeks').map((r) => r.delay_days))).toBe(MAX_DELAY_DAYS)
  })
})

describe('releaseDate', () => {
  const anchor = new Date('2026-11-02T10:00:00Z')

  test('immediate and delay follow the anchor', () => {
    expect(releaseDate({ ...DEFAULT_DRIP_RULE }, anchor)).toEqual(anchor)
    expect(releaseDate({ ...DEFAULT_DRIP_RULE, mode: 'delay', delay_days: 7 }, anchor)).toEqual(
      new Date(anchor.getTime() + 7 * DAY)
    )
  })

  test('no anchor means no date, except for fixed dates', () => {
    expect(releaseDate({ ...DEFAULT_DRIP_RULE, mode: 'delay', delay_days: 7 }, null)).toBeNull()
    expect(releaseDate({ ...DEFAULT_DRIP_RULE, mode: 'date', release_at: '2026-12-01T09:00:00Z' }, null)).toEqual(
      new Date('2026-12-01T09:00:00Z')
    )
    expect(releaseDate({ ...DEFAULT_DRIP_RULE, mode: 'date', release_at: null }, anchor)).toBeNull()
  })
})

describe('timeUntil', () => {
  const now = new Date('2026-11-02T10:00:00Z')

  test('days and hours', () => {
    expect(timeUntil(new Date(now.getTime() + 2 * DAY + 5 * 3600 * 1000), now)).toEqual({ days: 2, hours: 5 })
  })

  test('never negative', () => {
    expect(timeUntil(new Date(now.getTime() - DAY), now)).toEqual({ days: 0, hours: 0 })
  })
})

describe('datetime-local round trip', () => {
  test('converts both ways', () => {
    const iso = '2026-11-09T08:30:00.000Z'
    expect(fromLocalInput(toLocalInput(iso))).toBe(iso)
  })

  test('empty and invalid values', () => {
    expect(toLocalInput(null)).toBe('')
    expect(toLocalInput('nope')).toBe('')
    expect(fromLocalInput('')).toBeNull()
    expect(fromLocalInput('nope')).toBeNull()
  })
})

describe('planKind', () => {
  const r = (over = {}) => ({ ...DEFAULT_DRIP_RULE, ...over })
  const three = [r(), r(), r()]

  test('reads back every plan it writes', () => {
    for (const kind of ['all', 'steady', 'finish']) {
      expect(planKind(true, planRules(kind, three))).toBe(kind)
    }
    expect(planKind(true, planRules('steady', three, { every: 10, unit: 'days', wait: true }))).toBe('steady')
  })

  test('is everything at once while the schedule is off', () => {
    expect(planKind(false, planRules('steady', three))).toBe('all')
  })

  test('is chapter by chapter as soon as one chapter differs', () => {
    expect(planKind(true, [r(), r({ mode: 'date', release_at: '2026-12-01T00:00:00Z' }), r()])).toBe('each')
    expect(planKind(true, [r(), r({ require_previous: true }), r()])).toBe('each')
    expect(planKind(true, [r(), r({ available_days: 7 }), r()])).toBe('each')
    expect(planKind(true, [r(), r({ mode: 'delay', delay_days: 7 }), r({ mode: 'delay', delay_days: 9 })])).toBe('each')
  })

  test('never makes the first chapter wait for another', () => {
    expect(planRules('finish', three).map((x) => x.require_previous)).toEqual([false, true, true])
    expect(planRules('each', three)).toBe(three)
  })
})

describe('withWaiting', () => {
  test('changes the waiting only, also with a gap longer than the pace field allows', () => {
    const rules = everyInterval(Array.from({ length: 3 }, () => ({ ...DEFAULT_DRIP_RULE })), 400, 'days')
    expect(withWaiting(rules, true).map((r) => [r.delay_days, r.require_previous])).toEqual([[0, false], [400, true], [800, true]])
    expect(withWaiting(withWaiting(rules, true), false)).toEqual(rules)
  })
})

describe('withoutEmptyDates', () => {
  test('a date rule without its date opens right away, the rest is kept', () => {
    const empty = { ...DEFAULT_DRIP_RULE, mode: 'date', require_previous: true }
    const dated = { ...DEFAULT_DRIP_RULE, mode: 'date', release_at: '2027-01-04T09:00:00.000Z' }
    const later = { ...DEFAULT_DRIP_RULE, mode: 'delay', delay_days: 3 }
    expect(withoutEmptyDates([empty, dated, later])).toEqual([{ ...empty, mode: 'immediate' }, dated, later])
  })
})

describe('paceStep', () => {
  test('finds the gap between chapters', () => {
    const rules = [DEFAULT_DRIP_RULE, DEFAULT_DRIP_RULE, DEFAULT_DRIP_RULE]
    expect(paceStep(everyInterval(rules, 2, 'weeks'))).toBe(14)
    expect(paceStep(rules)).toBe(0)
    expect(paceStep([{ ...DEFAULT_DRIP_RULE, mode: 'delay', delay_days: 3 }])).toBe(null)
  })
})

describe('buildIcs', () => {
  const now = new Date('2026-11-02T10:00:00Z')

  test('one event per release, escaped and CRLF-terminated', () => {
    const ics = buildIcs('Seller; Bootcamp', [
      { uid: 'chapter_3', title: 'Week 3, payments', start: new Date('2026-11-07T09:30:00Z'), url: 'https://a.test/course/x' },
      { uid: 'chapter_4', title: 'Week 4', start: new Date('2026-11-14T09:30:00Z') },
    ], now)
    expect(ics.startsWith('BEGIN:VCALENDAR\r\n')).toBe(true)
    expect(ics.endsWith('END:VCALENDAR\r\n')).toBe(true)
    expect(ics).toContain('X-WR-CALNAME:Seller\\; Bootcamp')
    expect(ics).toContain('SUMMARY:Week 3\\, payments')
    expect(ics).toContain('DTSTART:20261107T093000Z')
    expect(ics).toContain('DTEND:20261107T100000Z')
    expect(ics).toContain('DTSTAMP:20261102T100000Z')
    expect(ics).toContain('UID:chapter_3@learnhouse')
    expect(ics).toContain('URL:https://a.test/course/x')
    expect(ics.match(/BEGIN:VEVENT/g)).toHaveLength(2)
  })
})
