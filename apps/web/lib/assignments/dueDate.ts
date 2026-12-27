type ParsedDueDate = { at: Date; hasTime: boolean }

// Parse the assignment due date the SAME way the server does in
// `_is_assignment_past_due` (apps/api/.../assignments.py):
//   - the value is a free-form ISO-ish string; unparseable/empty means "no
//     deadline" so a malformed value never locks a student out,
//   - a value with a UTC offset is an exact instant,
//   - without one the wall-clock parts are what matter. We build a LOCAL Date
//     from those parts instead of letting `new Date(...)` treat a bare
//     "2026-06-12" as UTC midnight; that shift alone could mark an assignment
//     overdue a day early (or late) depending on the viewer's offset.
export function parseDueDate(raw?: string | null): ParsedDueDate | null {
  if (!raw || !String(raw).trim()) return null
  const value = String(raw).trim()
  const match = value.match(
    /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?(Z|[+-]\d{2}(?::?\d{2})?)?)?/i
  )
  if (!match) return null
  const [, year, month, day, hours, minutes, seconds, offset] = match
  const hasTime = hours !== undefined
  const parts = [
    Number(year),
    Number(month) - 1,
    Number(day),
    Number(hours ?? 0),
    Number(minutes ?? 0),
    Number(seconds ?? 0),
  ] as const
  const at = offset ? new Date(Date.UTC(...parts) - offsetMs(offset)) : new Date(...parts)
  if (Number.isNaN(at.getTime())) return null
  return { at, hasTime }
}

function offsetMs(offset: string): number {
  if (/^z$/i.test(offset)) return 0
  const digits = offset.slice(1).replace(':', '')
  const minutes = Number(digits.slice(0, 2)) * 60 + Number(digits.slice(2) || 0)
  return (offset.startsWith('-') ? -minutes : minutes) * 60_000
}

// Shared by every "submit" affordance so they all gate on the exact same rule.
export function isAssignmentPastDue(raw?: string | null, now: number = Date.now()): boolean {
  const parsed = parseDueDate(raw)
  if (!parsed) return false
  const cutoff = new Date(parsed.at)
  // A date-only deadline means "end of that day" server-side (the cutoff is
  // shifted to the following midnight), so the due date itself is still on time.
  if (!parsed.hasTime) cutoff.setDate(cutoff.getDate() + 1)
  return cutoff.getTime() < now
}
