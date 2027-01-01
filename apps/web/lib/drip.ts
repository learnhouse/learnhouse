/**
 * Drip content helpers shared by the schedule editor and the learner views.
 *
 * Mirrors the API's rules (apps/api/src/services/courses/drip.py): a chapter
 * opens right away, a number of days after the learner's schedule starts
 * (their enrollment, or the cohort start date), or at a fixed date. It can
 * also wait for the previous chapter or other chosen chapters to be
 * completed, and close again a number of days after it opens.
 */

export type DripAnchor = 'enrollment' | 'fixed_date'
export type DripReleaseMode = 'immediate' | 'delay' | 'date'
export type DripLockReason = 'schedule' | 'enrollment' | 'previous' | 'prerequisites' | 'closed'

export interface DripSettings {
  enabled: boolean
  anchor: DripAnchor
  start_date: string | null
  early_access_usergroups: string[]
  notify_email: boolean
}

export interface DripRule {
  mode: DripReleaseMode
  delay_days: number
  release_at: string | null
  require_previous: boolean
  require_chapters: string[]
  available_days: number | null
}

export const DEFAULT_DRIP_SETTINGS: DripSettings = {
  enabled: false,
  anchor: 'enrollment',
  start_date: null,
  early_access_usergroups: [],
  notify_email: false,
}

export const DEFAULT_DRIP_RULE: DripRule = {
  mode: 'immediate',
  delay_days: 0,
  release_at: null,
  require_previous: false,
  require_chapters: [],
  available_days: null,
}

export const MAX_DELAY_DAYS = 3650

const DAY_MS = 24 * 60 * 60 * 1000

export function normalizeRule(rule: Partial<DripRule> | null | undefined): DripRule {
  return { ...DEFAULT_DRIP_RULE, ...(rule || {}) }
}

/**
 * One chapter every `every` days (or weeks): the first chapter opens on day 0,
 * the next one `every` later, and so on. Keeps each chapter's
 * "require previous" choice.
 */
export function everyInterval(
  rules: DripRule[],
  every: number,
  unit: 'days' | 'weeks'
): DripRule[] {
  const step = Math.max(1, Math.floor(every)) * (unit === 'weeks' ? 7 : 1)
  return rules.map((rule, index) => ({
    ...rule,
    mode: index === 0 ? 'immediate' : 'delay',
    delay_days: Math.min(index * step, MAX_DELAY_DAYS),
    release_at: null,
  }))
}

/**
 * How a course hands out its chapters, in the words the editor uses:
 * everything at once, one every few days, each after the one before, or
 * chapter by chapter.
 */
export type PlanKind = 'all' | 'steady' | 'finish' | 'each'

/** Days between one chapter and the next, 0 when they open together, null when irregular. */
export function paceStep(rules: DripRule[]): number | null {
  const opens = rules.map((r) => (r.mode === 'date' ? NaN : r.mode === 'delay' ? r.delay_days : 0))
  const step = opens[1] ?? 0
  return opens.every((day, index) => day === index * step) ? step : null
}

export function planKind(enabled: boolean, rules: DripRule[]): PlanKind {
  if (!enabled) return 'all'
  const rest = rules.slice(1)
  const waiting = rest.filter((r) => r.require_previous).length
  const step = paceStep(rules)
  const special = rules.some((r) => r.require_chapters.length > 0 || r.available_days)
  if (step === null || special || (waiting && waiting < rest.length)) return 'each'
  if (step) return 'steady'
  return waiting ? 'finish' : 'all'
}

/** Every chapter's rule for a kind of plan; 'each' keeps what is there. */
export function planRules(
  kind: PlanKind,
  rules: DripRule[],
  options: { every?: number; unit?: 'days' | 'weeks'; wait?: boolean } = {}
): DripRule[] {
  if (kind === 'each') return rules
  const wait = kind === 'finish' || (kind === 'steady' && !!options.wait)
  const plain = rules.map((_, index) => ({ ...DEFAULT_DRIP_RULE, require_previous: wait && index > 0 }))
  return kind === 'steady' ? everyInterval(plain, options.every ?? 1, options.unit ?? 'weeks') : plain
}

/** The same openings, with every chapter also waiting for the one before it, or none. */
export function withWaiting(rules: DripRule[], wait: boolean): DripRule[] {
  return rules.map((rule, index) => ({ ...rule, require_previous: wait && index > 0 }))
}

/** The longest pace that still gives every chapter a day of its own. */
export function maxPace(chapters: number, unit: 'days' | 'weeks'): number {
  const days = Math.floor(MAX_DELAY_DAYS / Math.max(1, chapters - 1))
  return Math.min(365, Math.max(1, unit === 'weeks' ? Math.floor(days / 7) : days))
}

/**
 * The rules for the course's chapters as they are now, in their order: some may
 * have moved, come or gone since the rules were set. A rule goes with its
 * chapter, and a chapter without one here keeps the `rule` it came with. A plan
 * that was picked (`plan`) is laid out again from the first chapter instead: it
 * is about places, not about these chapters. A required chapter that was deleted
 * is dropped: it holds nobody back, and the API refuses it.
 */
export function rulesFor(
  now: { chapter_uuid: string; name: string; rule?: Partial<DripRule> | null }[],
  rows: { chapter_uuid: string; name: string; rule: DripRule }[],
  plan: PlanKind | null = null
): { chapter_uuid: string; name: string; rule: DripRule }[] {
  const byChapter = new Map(rows.map((row) => [row.chapter_uuid, row.rule]))
  const exists = new Set(now.map((c) => c.chapter_uuid))
  const own = now.map((c) => {
    const rule = normalizeRule(byChapter.get(c.chapter_uuid) ?? c.rule)
    return { ...rule, require_chapters: rule.require_chapters.filter((uuid) => exists.has(uuid)) }
  })
  const same = now.length === rows.length && now.every((c, i) => c.chapter_uuid === rows[i].chapter_uuid)
  const set = rows.map((row) => row.rule)
  const rules =
    !plan || plan === 'each' || same
      ? own
      : planRules(plan, own, {
          every: Math.min(paceStep(set) || 7, Math.floor(MAX_DELAY_DAYS / Math.max(1, now.length - 1))),
          unit: 'days',
          wait: !!set[1]?.require_previous,
        })
  return now.map((c, i) => ({ chapter_uuid: c.chapter_uuid, name: c.name, rule: rules[i] }))
}

/** A date rule still waiting for its date opens right away; the API refuses it even with the schedule off. */
export function withoutEmptyDates(rules: DripRule[]): DripRule[] {
  return rules.map((rule) => (rule.mode === 'date' && !rule.release_at ? { ...rule, mode: 'immediate' } : rule))
}

/**
 * When a chapter opens for a learner whose schedule started at `anchor`
 * (null when it depends on something other than time, e.g. a learner who
 * has not enrolled yet).
 */
export function releaseDate(rule: DripRule, anchor: Date | null): Date | null {
  if (rule.mode === 'date') return rule.release_at ? new Date(rule.release_at) : null
  if (!anchor) return null
  const days = rule.mode === 'delay' ? rule.delay_days : 0
  return new Date(anchor.getTime() + days * DAY_MS)
}

/** Whole days and remaining hours until `target`, never negative. */
export function timeUntil(target: Date, now: Date = new Date()): { days: number; hours: number } {
  const ms = Math.max(0, target.getTime() - now.getTime())
  const days = Math.floor(ms / DAY_MS)
  const hours = Math.floor((ms - days * DAY_MS) / (60 * 60 * 1000))
  return { days, hours }
}

/** `<input type="datetime-local">` value for an ISO date, in local time. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** ISO date (UTC) from a `datetime-local` value read as local time. */
export function fromLocalInput(value: string): string | null {
  if (!value) return null
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? null : d.toISOString()
}

export interface CalendarEvent {
  uid: string
  title: string
  start: Date
  url?: string
}

function icsDate(d: Date): string {
  return d.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
}

function icsText(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/\n/g, '\\n').replace(/([,;])/g, '\\$1')
}

/** An .ics calendar with one 30-minute event per upcoming chapter release. */
export function buildIcs(calendarName: string, events: CalendarEvent[], now: Date = new Date()): string {
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//LearnHouse//Drip content//EN',
    'CALSCALE:GREGORIAN',
    `X-WR-CALNAME:${icsText(calendarName)}`,
  ]
  for (const e of events) {
    lines.push(
      'BEGIN:VEVENT',
      `UID:${e.uid}@learnhouse`,
      `DTSTAMP:${icsDate(now)}`,
      `DTSTART:${icsDate(e.start)}`,
      `DTEND:${icsDate(new Date(e.start.getTime() + 30 * 60 * 1000))}`,
      `SUMMARY:${icsText(e.title)}`,
      ...(e.url ? [`URL:${e.url}`] : []),
      'END:VEVENT'
    )
  }
  lines.push('END:VCALENDAR')
  return lines.join('\r\n') + '\r\n'
}
