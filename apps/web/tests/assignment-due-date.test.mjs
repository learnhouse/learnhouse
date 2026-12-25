import { describe, expect, test } from 'bun:test'
import { isAssignmentPastDue, parseDueDate } from '../lib/assignments/dueDate.ts'

const utc = (iso) => Date.parse(iso)

describe('assignment due dates', () => {
  test('a UTC offset makes the deadline an exact instant', () => {
    for (const raw of [
      '2026-06-12T18:00:00+09:00',
      '2026-06-12T18:00:00.250+0900',
      '2026-06-12 18:00+09',
      '2026-06-12T09:00:00Z',
      '2026-06-12T01:00:00-08:00',
      '2026-06-12T14:30:00+05:30',
    ]) {
      expect(parseDueDate(raw).at.toISOString()).toBe('2026-06-12T09:00:00.000Z')
      expect(isAssignmentPastDue(raw, utc('2026-06-12T08:59:00Z'))).toBe(false)
      expect(isAssignmentPastDue(raw, utc('2026-06-12T09:01:00Z'))).toBe(true)
    }
  })

  test('a time without an offset stays a wall-clock time', () => {
    const at = new Date(2026, 5, 12, 18, 0, 0).getTime()
    expect(parseDueDate('2026-06-12T18:00:00')).toEqual({ at: new Date(at), hasTime: true })
    expect(isAssignmentPastDue('2026-06-12T18:00:00', at - 1)).toBe(false)
    expect(isAssignmentPastDue('2026-06-12T18:00:00', at + 1)).toBe(true)
  })

  test('a date alone is on time until the end of that day', () => {
    expect(parseDueDate('2026-06-12')).toEqual({ at: new Date(2026, 5, 12), hasTime: false })
    expect(isAssignmentPastDue('2026-06-12', new Date(2026, 5, 12, 23, 59).getTime())).toBe(false)
    expect(isAssignmentPastDue('2026-06-12', new Date(2026, 5, 13, 0, 1).getTime())).toBe(true)
  })

  test('an empty or malformed value never closes an assignment', () => {
    for (const raw of [undefined, null, '', '   ', 'soon']) {
      expect(parseDueDate(raw)).toBeNull()
      expect(isAssignmentPastDue(raw)).toBe(false)
    }
  })
})
