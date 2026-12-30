'use client'

import type { TFunction } from 'i18next'
import React, { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { BellRinging, CalendarBlank, CaretDown, Check, Flag, LockSimple, Star, Users } from '@phosphor-icons/react'
import { Switch } from '@components/ui/switch'
import { useCourse } from '@components/Contexts/CourseContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import { getUserGroups } from '@services/usergroups/usergroups'
import { asArray } from '@services/utils/ts/requests'
import { queryKeys } from '@/lib/query/keys'
import { DripSchedule, getDripSchedule, updateDripSchedule } from '@services/courses/drip'
import {
  DEFAULT_DRIP_SETTINGS,
  DripAnchor,
  DripReleaseMode,
  DripRule,
  DripSettings,
  MAX_DELAY_DAYS,
  PlanKind,
  fromLocalInput,
  maxPace,
  normalizeRule,
  paceStep,
  planKind,
  planRules,
  releaseDate,
  rulesFor,
  toLocalInput,
  withWaiting,
  withoutEmptyDates,
} from '@/lib/drip'
import { SectionCard, SettingRow } from '@components/Dashboard/Shared/DashKit/DashKit'
import { ItemEmoji, getItemEmoji } from '@components/Objects/Courses/ChapterEmoji/ChapterEmoji'
import { EditorPage, EditorSkeleton, ErrorNotice } from '../courseEditorUi'
import { activityDisplay } from '../activityDisplay'
import { useSectionDraft } from '../courseEditorSave'

const FIELD =
  'h-8 px-2.5 rounded-lg bg-white text-[13px] font-medium text-neutral-900 ring-1 ring-inset ring-neutral-200 hover:ring-neutral-300 focus:outline-none focus:ring-2 focus:ring-neutral-900/15'

const KINDS: PlanKind[] = ['all', 'steady', 'finish', 'each']

type EditCourseScheduleProps = {
  orgslug: string
}

type ChapterRow = { chapter_uuid: string; name: string; rule: DripRule }

function formatDateTime(date: Date, locale: string) {
  return date.toLocaleString(locale, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

// A number you can clear and retype: only valid values are passed on.
function NumberInput({
  value,
  min = 1,
  max,
  onChange,
  className = 'w-16',
  ...rest
}: {
  value: number
  min?: number
  max: number
  onChange: (value: number) => void
  className?: string
  'aria-label': string
}) {
  const [typed, setTyped] = useState<string | null>(null)
  return (
    <input
      type="number"
      min={min}
      max={max}
      value={typed ?? value}
      onChange={(e) => {
        setTyped(e.target.value)
        const next = Math.floor(Number(e.target.value))
        if (e.target.value !== '' && next >= min) onChange(Math.min(max, next))
      }}
      onBlur={() => setTyped(null)}
      className={`${FIELD} text-center tabular-nums ${className}`}
      {...rest}
    />
  )
}

// What a chapter's rule means, in one line: "Opens 7 days after they join, and
// once “Basics” is finished".
function ruleSummary(rule: DripRule, previous: string | undefined, anchor: DripAnchor, t: TFunction, locale: string): string {
  const S = 'dashboard.courses.schedule.summary'
  const own = anchor === 'enrollment'
  const waits = rule.require_previous && !!previous
  const parts: string[] = []
  if (rule.mode === 'date') {
    parts.push(
      rule.release_at
        ? t(`${S}.date`, { defaultValue: 'Opens on {{date}}', date: formatDateTime(new Date(rule.release_at), locale) })
        : t(`${S}.no_date`, 'Pick a date')
    )
  } else if (rule.mode === 'delay' && rule.delay_days > 0) {
    parts.push(
      own
        ? t(`${S}.delay_enroll`, { defaultValue: 'Opens {{count}} days after they join', count: rule.delay_days })
        : t(`${S}.delay_start`, { defaultValue: 'Opens {{count}} days after the start date', count: rule.delay_days })
    )
  } else if (waits) {
    parts.push(t(`${S}.finish`, { defaultValue: 'Opens when they finish “{{name}}”', name: previous }))
  } else {
    parts.push(own ? t(`${S}.now`, 'Opens right away') : t(`${S}.start`, 'Opens on the start date'))
  }
  if (waits && (rule.mode === 'date' || (rule.mode === 'delay' && rule.delay_days > 0))) {
    parts.push(t(`${S}.after_previous`, { defaultValue: 'and once “{{name}}” is finished', name: previous }))
  }
  if (rule.require_chapters.length) {
    parts.push(t(`${S}.requires`, { defaultValue: 'and once {{count}} other chapters are finished', count: rule.require_chapters.length }))
  }
  if (rule.available_days) {
    parts.push(t(`${S}.closes`, { defaultValue: 'closes {{count}} days later', count: rule.available_days }))
  }
  return parts.join(', ')
}

export default function EditCourseSchedule(props: EditCourseScheduleProps) {
  const session = useLHSession() as any
  const access_token = session?.data?.tokens?.access_token
  const course = useCourse() as any
  const courseUuid: string = course?.courseStructure?.course_uuid
  const cleanUuid = courseUuid?.replace(/^course_/, '')

  const { data } = useQuery<DripSchedule>({
    queryKey: ['course', cleanUuid, 'drip'],
    queryFn: async () => {
      const res = await getDripSchedule(courseUuid, access_token)
      if (!res.success) throw new Error(res.data?.detail || 'Failed to load schedule')
      return res.data
    },
    enabled: !!(courseUuid && access_token),
    refetchOnWindowFocus: false,
  })

  if (!data) {
    return (
      <EditorPage>
        <EditorSkeleton sections={2} rows={2} />
      </EditorPage>
    )
  }

  return (
    <ScheduleEditor
      key={cleanUuid}
      schedule={data}
      courseUuid={courseUuid}
      accessToken={access_token}
      orgslug={props.orgslug}
    />
  )
}

function ScheduleEditor(props: {
  schedule: DripSchedule
  courseUuid: string
  accessToken: string
  orgslug: string
}) {
  const { t, i18n } = useTranslation()
  const locale = i18n.language || 'en'
  const queryClient = useQueryClient()
  const { courseUuid, accessToken: access_token } = props
  const cleanUuid = courseUuid.replace(/^course_/, '')

  // The schedule is a draft in the editor save store: the header Save sends it,
  // and it survives switching tabs.
  type ScheduleDraft = {
    settings: DripSettings
    chapters: ChapterRow[]
    // The plan picked in this draft, null while nobody picked one. Rules set by
    // hand can look like a steady pace: only this says which it is.
    plan: PlanKind | null
    // Rules set chapter by chapter, by chapter: looking at another plan replaces
    // them in the draft, and coming back brings them back.
    kept: Record<string, DripRule> | null
    // Whether those rules were changed by hand here.
    edited: boolean
  }
  const fromServer = useMemo<Pick<ScheduleDraft, 'settings' | 'chapters'>>(
    () => ({
      settings: { ...DEFAULT_DRIP_SETTINGS, ...props.schedule.settings },
      chapters: (Array.isArray(props.schedule.chapters) ? props.schedule.chapters : []).map((c) => ({
        ...c,
        rule: normalizeRule(c.rule),
      })),
    }),
    [props.schedule]
  )

  const draft = useSectionDraft<ScheduleDraft>('schedule', {
    label: t('dashboard.courses.settings.tabs.schedule', 'Schedule'),
    tab: 'schedule',
    validate: (value: ScheduleDraft) => {
      // A chapter deleted since, on another tab, has nothing left to ask.
      const [latest] = queryClient
        .getQueryCache()
        .findAll({ queryKey: queryKeys.courses.meta(cleanUuid) })
        .sort((a, b) => b.state.dataUpdatedAt - a.state.dataUpdatedAt)
      const now = (latest?.state.data as any)?.chapters
      const chapters = now ? value.chapters.filter((row) => now.some((c: any) => c.chapter_uuid === row.chapter_uuid)) : value.chapters
      return scheduleError({ ...value, chapters }, t)
    },
    save: async (value: ScheduleDraft) => {
      // The outline is saved just before this, maybe from another tab: the
      // rules go to the chapters it has now, in the order it has now.
      const failed = (res: any) =>
        new Error(
          typeof res.data?.detail === 'string'
            ? res.data.detail
            : t('dashboard.courses.schedule.toasts.save_error', 'Could not save the schedule')
        )
      const now = await getDripSchedule(courseUuid, access_token)
      if (!now.success) throw failed(now)
      const rows = rulesFor(now.data.chapters, value.chapters, value.plan)
      const problem = scheduleError({ settings: value.settings, chapters: rows }, t)
      if (problem) throw new Error(problem)
      const res = await updateDripSchedule(
        courseUuid,
        {
          settings: value.settings,
          chapters: rows.map((c) => ({ chapter_uuid: c.chapter_uuid, rule: c.rule })),
        },
        access_token
      )
      if (!res.success) throw failed(res)
      queryClient.setQueryData(['course', cleanUuid, 'drip'], res.data)
    },
  })
  const setDraft = draft.set
  const P = 'dashboard.courses.schedule.plan'
  const org = useOrg() as any
  const course = useCourse() as any
  // The chapters themselves: their emoji and what is inside. In the order they
  // have on the Content tab, even when that still waits for Save.
  const outline: any[] = course?.courseStructure?.chapters ?? []
  const { settings, chapters: set } = draft.value ?? fromServer
  const { plan = null, kept = null, edited = false } = draft.value ?? {}
  // Rules already saved are shown as they are; a plan picked here is laid out.
  const chapters: ChapterRow[] = outline.length
    ? rulesFor(outline.map((c) => ({ ...c, rule: c.drip_rule })), set, plan)
    : set
  const rules = chapters.map((c) => c.rule)
  // With the schedule off, a start date kept from before means nothing: the
  // course is open to whoever joins.
  const anchor: DripAnchor = settings.enabled ? settings.anchor : 'enrollment'
  const own = anchor === 'enrollment'

  // Chosen by hand, the plan stays "chapter by chapter" even while its rules
  // still look like one of the others.
  const [byHand, setByHand] = useState(false)
  const kind: PlanKind = settings.enabled && (byHand || plan === 'each') ? 'each' : planKind(settings.enabled, rules)

  const step = paceStep(rules)
  const [pickedUnit, setPickedUnit] = useState<'days' | 'weeks'>(() => (step && step % 7 ? 'days' : 'weeks'))
  // 10 days can't be shown in weeks.
  const unit = step && step % 7 ? 'days' : pickedUnit
  const every = step ? (unit === 'weeks' ? step / 7 : step) : 1
  const waiting = rules.length > 1 && rules[1].require_previous

  const { data: groups } = useQuery({
    queryKey: queryKeys.usergroups.list(org?.id),
    queryFn: () => getUserGroups(org.id, access_token),
    select: (res: any) => asArray<{ usergroup_uuid: string; name: string }>(res),
    enabled: !!(org?.id && access_token),
    staleTime: 60_000,
  })

  const update = (
    patch: Partial<DripSettings>,
    nextRules: DripRule[] = rules,
    picked: Partial<Pick<ScheduleDraft, 'plan' | 'kept' | 'edited'>> = {}
  ) =>
    setDraft({
      plan,
      kept,
      edited,
      ...picked,
      settings: { ...settings, ...patch },
      chapters: chapters.map((row, i) => ({ ...row, rule: nextRules[i] })),
    })

  const updateRule = (index: number, patch: Partial<DripRule>) => {
    setByHand(true)
    update({}, rules.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)), { plan: 'each', edited: true })
  }

  // What to keep of the rules on screen before another plan replaces them.
  const keepRules = () => {
    if (planKind(true, rules) === 'each' || (kind === 'each' && edited)) return Object.fromEntries(chapters.map((c) => [c.chapter_uuid, c.rule]))
    return kind === 'each' ? null : kept
  }

  const choose = (next: PlanKind) => {
    if (next === kind) return
    setByHand(next === 'each')
    if (next === 'each') {
      update({ enabled: true, anchor }, chapters.map((c) => kept?.[c.chapter_uuid] ?? c.rule), { plan: next, edited: !!kept })
      return
    }
    const picked = { plan: next, kept: keepRules() }
    // Everything at once, for each learner, is simply no schedule. A course
    // that opens on a date keeps its date.
    if (next === 'all' && own) update({ enabled: false, anchor }, withoutEmptyDates(rules), { ...picked, plan: null })
    else update({ enabled: true, anchor }, planRules(next, rules, { every: 1, unit: 'weeks' }), picked)
  }

  const setPace = (amount: number, nextUnit: 'days' | 'weeks') => {
    setPickedUnit(nextUnit)
    update({}, planRules('steady', rules, { every: Math.min(amount, maxPace(rules.length, nextUnit)), unit: nextUnit, wait: waiting }), { plan: 'steady' })
  }

  const setAnchor = (next: DripAnchor) => {
    if (kind !== 'all') return update({ anchor: next })
    const on = next === 'fixed_date'
    update({ anchor: next, enabled: on }, planRules('all', rules), { plan: on ? 'all' : null, kept: keepRules() })
  }

  const toggleEarlyAccess = (uuid: string) => {
    const on = settings.early_access_usergroups
    update({ early_access_usergroups: on.includes(uuid) ? on.filter((u) => u !== uuid) : [...on, uuid] })
  }

  // The dates shown: from the start date, or as if someone joined today.
  const startsAt = useMemo(() => {
    if (anchor === 'fixed_date') return settings.start_date ? new Date(settings.start_date) : null
    const today = new Date()
    today.setSeconds(0, 0)
    return today
  }, [anchor, settings.start_date])

  return (
    <EditorPage>
      {draft.error && <ErrorNotice>{draft.error}</ErrorNotice>}

      <SectionCard
        title={t(`${P}.question`, 'When do chapters open?')}
        description={t(`${P}.hint`, 'Learners always see what is coming next, and when.')}
      >
        <div role="radiogroup" aria-label={t(`${P}.question`, 'When do chapters open?')} className="grid grid-cols-2 gap-3 xl:grid-cols-4" data-testid="drip-plan">
          {KINDS.map((k) => (
            <PlanCard
              key={k}
              kind={k}
              selected={kind === k}
              // One after the other takes two chapters.
              disabled={(k === 'steady' || k === 'finish') && chapters.length < 2}
              onClick={() => choose(k)}
              title={t(`${P}.${k}_title`)}
              description={t(`${P}.${k}_description`)}
            />
          ))}
        </div>

        {/* The choice, as a sentence to complete */}
        <div className="mt-5 flex flex-col gap-3 text-sm text-neutral-600">
          {kind === 'steady' && (
            <div className="flex flex-wrap items-center gap-2">
              <span>{t(`${P}.every`, 'A new chapter opens every')}</span>
              <NumberInput
                value={every}
                max={maxPace(chapters.length, unit)}
                onChange={(value) => setPace(value, unit)}
                className="w-14"
                aria-label={t('dashboard.courses.schedule.interval.amount', 'Interval')}
              />
              <Pick
                value={unit}
                onChange={(value) => setPace(every, value)}
                label={t('dashboard.courses.schedule.interval.unit', 'Unit')}
                options={[
                  ['days', t('dashboard.courses.schedule.interval.days', 'days')],
                  ['weeks', t('dashboard.courses.schedule.interval.weeks', 'weeks')],
                ]}
              />
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <span>{kind === 'all' ? t(`${P}.course`, 'The course opens') : t(`${P}.first`, 'The first one opens')}</span>
            <Pick
              value={anchor}
              onChange={setAnchor}
              label={t(`${P}.first_label`, 'When the first chapter opens')}
              options={[
                ['enrollment', t(`${P}.on_join`, 'when each learner joins')],
                ['fixed_date', t(`${P}.on_date`, 'on the same day for everyone')],
              ]}
            />
            {!own && (
              <input
                type="datetime-local"
                value={toLocalInput(settings.start_date)}
                onChange={(e) => update({ start_date: fromLocalInput(e.target.value) })}
                className={FIELD}
                aria-label={t('dashboard.courses.schedule.anchor.start_date', 'Cohort starts on')}
              />
            )}
          </div>
          {kind === 'steady' && chapters.length > 1 && (
            <label className="flex w-fit cursor-pointer items-center gap-2.5">
              <Switch checked={waiting} onCheckedChange={(on) => update({}, withWaiting(rules, on), { plan: 'steady' })} />
              <span>{t(`${P}.also_wait`, 'Also wait until they finish the chapter before')}</span>
            </label>
          )}
        </div>
      </SectionCard>

      {kind !== 'all' && (
        <SectionCard
          title={own ? t(`${P}.list_join`, 'For someone who joins today') : t(`${P}.list_date`, 'For everyone in the course')}
          bodyClassName="px-5 pb-3 pt-2"
        >
          {chapters.length === 0 ? (
            <p className="py-3 text-sm text-neutral-400">
              {t('dashboard.courses.schedule.chapters.empty', 'Add chapters to this course to schedule them.')}
            </p>
          ) : (
            <ol className="divide-y divide-neutral-100">
              {chapters.map((row, index) => {
                const previous = chapters[index - 1]?.name
                const chapter = outline.find((c) => c.chapter_uuid === row.chapter_uuid)
                const waitsOnly = row.rule.mode === 'immediate' && row.rule.require_previous && index > 0
                return (
                  <li key={row.chapter_uuid} data-testid="drip-chapter" className="py-3.5">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                      <DateTile date={waitsOnly ? null : releaseDate(row.rule, startsAt)} waits={waitsOnly} locale={locale} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-neutral-900">
                          <ItemEmoji item={chapter} />
                          <span>{row.name}</span>
                        </p>
                        <p className={`text-[13px] ${row.rule.mode === 'date' && !row.rule.release_at ? 'text-rose-600' : 'text-neutral-500'}`}>
                          {ruleSummary(row.rule, previous, anchor, t, locale)}
                        </p>
                      </div>
                      {kind === 'each' && (
                        <ChapterRuleControls
                          rule={row.rule}
                          anchor={anchor}
                          earlier={chapters.slice(0, index)}
                          onChange={(patch) => updateRule(index, patch)}
                        />
                      )}
                    </div>
                    <ChapterContents activities={chapter?.activities ?? []} />
                  </li>
                )
              })}
            </ol>
          )}
        </SectionCard>
      )}

      {settings.enabled && !(kind === 'all' && own) && (
        <SectionCard title={t('dashboard.courses.editor.schedule.extras_title')} bodyClassName="divide-y divide-neutral-100 px-5 pb-5 pt-4">
          <div data-testid="drip-notify" className="pb-4">
            <SettingRow
              icon={<BellRinging size={16} />}
              title={t('dashboard.courses.schedule.notify.title', 'Email learners when a chapter opens')}
              description={t('dashboard.courses.schedule.notify.description', 'Enrolled learners get a short email with a link back to the course as soon as a scheduled chapter opens for them.')}
              control={
                <Switch
                  aria-label={t('dashboard.courses.schedule.notify.title', 'Email learners when a chapter opens')}
                  checked={settings.notify_email}
                  onCheckedChange={(on) => update({ notify_email: on })}
                />
              }
            />
          </div>
          <div data-testid="drip-early-access" className="pt-4">
            <SettingRow
              stackOnMobile
              icon={<Star size={16} />}
              title={t('dashboard.courses.schedule.early_access.title', 'Early access')}
              description={t('dashboard.courses.schedule.early_access.description', 'Members of these user groups get every chapter right away: staff, beta testers, a premium tier.')}
              control={
                <div className="flex flex-wrap gap-1.5 sm:max-w-md sm:justify-end">
                  {asArray<{ usergroup_uuid: string; name: string }>(groups).length === 0 ? (
                    <span className="text-xs text-neutral-400">
                      {t('dashboard.courses.schedule.early_access.empty', 'No user groups yet.')}
                    </span>
                  ) : (
                    asArray<{ usergroup_uuid: string; name: string }>(groups).map((g) => (
                      <PickChip
                        key={g.usergroup_uuid}
                        on={settings.early_access_usergroups.includes(g.usergroup_uuid)}
                        icon={<Users size={12} />}
                        onClick={() => toggleEarlyAccess(g.usergroup_uuid)}
                      >
                        {g.name}
                      </PickChip>
                    ))
                  )}
                </div>
              }
            />
          </div>
        </SectionCard>
      )}
    </EditorPage>
  )
}

function Pick<T extends string>({ value, onChange, options, label }: { value: T; onChange: (value: T) => void; options: [T, string][]; label: string }) {
  return (
    <span className="relative inline-flex max-w-full">
      <select value={value} onChange={(e) => onChange(e.target.value as T)} aria-label={label} className={`${FIELD} max-w-full cursor-pointer appearance-none truncate pe-8`}>
        {options.map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
      <CaretDown size={12} className="pointer-events-none absolute end-2.5 top-1/2 -translate-y-1/2 text-neutral-400" />
    </span>
  )
}

function PickChip({ on, icon, onClick, children }: { on: boolean; icon?: React.ReactNode; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`flex h-7 items-center gap-1 rounded-full px-2.5 text-xs font-medium transition-colors ${
        on ? 'bg-neutral-900 text-white' : 'bg-white text-neutral-600 ring-1 ring-inset ring-neutral-200 hover:bg-neutral-100'
      }`}
    >
      {on ? <Check size={12} weight="bold" /> : icon}
      <span>{children}</span>
    </button>
  )
}

// Three chapters on a line: open, on a later day, or behind the one before.
const PICTURE: Record<PlanKind, { gap: string; steps: React.ReactNode[] }> = {
  all: { gap: 'w-2', steps: ['1', '2', '3'] },
  steady: { gap: 'w-3 sm:w-6', steps: ['1', <CalendarBlank key="b" size={14} />, <CalendarBlank key="c" size={14} />] },
  finish: { gap: 'w-4', steps: [<Check key="a" size={13} weight="bold" />, '2', <LockSimple key="c" size={13} />] },
  each: { gap: 'w-3', steps: ['1', <CalendarBlank key="b" size={14} />, <Flag key="c" size={13} />] },
}
// How many of the three are open on the first day.
const OPEN_AT_START: Record<PlanKind, number> = { all: 3, steady: 1, finish: 2, each: 1 }

function PlanCard({
  kind,
  selected,
  disabled,
  onClick,
  title,
  description,
}: {
  kind: PlanKind
  selected: boolean
  disabled?: boolean
  onClick: () => void
  title: string
  description: string
}) {
  const { gap, steps } = PICTURE[kind]
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      disabled={disabled}
      onClick={onClick}
      className={`group flex flex-col rounded-xl p-1.5 text-start transition-shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/30 disabled:cursor-not-allowed disabled:opacity-50 ${
        selected ? 'ring-2 ring-neutral-900' : 'ring-1 ring-inset ring-neutral-200 hover:ring-neutral-300'
      }`}
    >
      <span className="flex h-20 w-full items-center justify-center rounded-lg bg-neutral-100/80" aria-hidden="true">
        {steps.map((step, i) => (
          <React.Fragment key={i}>
            {i > 0 && <span className={`h-px bg-neutral-300 ${gap}`} />}
            <span
              className={`flex size-7 items-center justify-center rounded-lg text-xs font-semibold tabular-nums ${
                i < OPEN_AT_START[kind]
                  ? 'bg-white text-neutral-900 shadow-[0_1px_2px_rgba(0,0,0,0.06)] ring-1 ring-neutral-900/[0.08]'
                  : 'border border-dashed border-neutral-300 text-neutral-400'
              }`}
            >
              {step}
            </span>
          </React.Fragment>
        ))}
      </span>
      <span className="block px-2 pb-2 pt-3">
        <span className="block text-sm font-semibold text-neutral-900">{title}</span>
        <span className="mt-0.5 block text-xs leading-snug text-neutral-500">{description}</span>
      </span>
    </button>
  )
}

// What opens with a chapter: each activity with its type.
function ChapterContents({ activities }: { activities: any[] }) {
  const { t } = useTranslation()
  const [all, setAll] = useState(false)
  if (!activities.length) {
    return (
      <p className="mt-2 text-xs text-neutral-400 ms-[60px]">{t('dashboard.courses.editor.content.empty_chapter', 'Nothing here yet')}</p>
    )
  }
  const LIMIT = 6
  const shown = all || activities.length <= LIMIT + 1 ? activities : activities.slice(0, LIMIT)
  return (
    <ul className="mt-2.5 flex flex-wrap gap-1.5 ms-[60px]">
      {shown.map((activity) => {
        const { Icon, displayNameKey, fallback } = activityDisplay(activity.activity_type, activity.activity_sub_type)
        const type = t(`dashboard.courses.structure.activity.types.${displayNameKey}`, fallback ?? '')
        return (
          <li
            key={activity.activity_uuid}
            data-testid="drip-activity"
            className="flex h-7 max-w-full items-center gap-1.5 rounded-lg bg-neutral-50 pe-2.5 ps-2 text-xs ring-1 ring-inset ring-neutral-200/60"
          >
            {getItemEmoji(activity) ? (
              <span aria-hidden="true" className="text-[13px] leading-none">{getItemEmoji(activity)}</span>
            ) : (
              <Icon size={13} className="shrink-0 text-neutral-500" />
            )}
            <span className="truncate font-medium text-neutral-800" dir="auto">{activity.name}</span>
            <span className="shrink-0 text-neutral-400">{type}</span>
            {activity.published === false && (
              <span className="shrink-0 font-medium text-amber-600">{t('dashboard.courses.structure.activity.status.draft')}</span>
            )}
          </li>
        )
      })}
      {shown.length < activities.length && (
        <li>
          <button
            type="button"
            onClick={() => setAll(true)}
            className="h-7 rounded-lg px-2.5 text-xs font-medium text-neutral-500 transition-colors hover:bg-neutral-100 hover:text-neutral-900"
          >
            {t('dashboard.courses.schedule.plan.show_more', { defaultValue: '{{count}} more', count: activities.length - shown.length })}
          </button>
        </li>
      )}
    </ul>
  )
}

// A page of a calendar, or a lock for a chapter that waits on another one.
function DateTile({ date, waits, locale }: { date: Date | null; waits: boolean; locale: string }) {
  return (
    <span
      data-testid="drip-opens"
      className="flex size-11 shrink-0 flex-col items-center justify-center rounded-xl bg-white text-neutral-900 shadow-[0_1px_2px_rgba(0,0,0,0.04)] ring-1 ring-neutral-900/[0.08]"
    >
      {date ? (
        <>
          <span className="text-[10px] font-medium leading-none text-neutral-500">{date.toLocaleDateString(locale, { month: 'short' })}</span>
          <span className="mt-1 text-base font-semibold leading-none tabular-nums">{date.toLocaleDateString(locale, { day: 'numeric' })}</span>
        </>
      ) : waits ? (
        <LockSimple size={16} className="text-neutral-400" />
      ) : (
        <CalendarBlank size={16} className="text-neutral-400" />
      )}
    </span>
  )
}

type When = DripReleaseMode | 'finish'

// One chapter's own settings: when it opens, then the rarer conditions.
function ChapterRuleControls({
  rule,
  anchor,
  earlier,
  onChange,
}: {
  rule: DripRule
  anchor: DripAnchor
  earlier: ChapterRow[]
  onChange: (patch: Partial<DripRule>) => void
}) {
  const { t } = useTranslation()
  const P = 'dashboard.courses.schedule.plan'
  const when: When = rule.mode === 'immediate' && rule.require_previous ? 'finish' : rule.mode
  const extras = rule.require_chapters.length + (rule.available_days ? 1 : 0) + (when !== 'finish' && rule.require_previous ? 1 : 0)
  const [open, setOpen] = useState(extras > 0)

  const setWhen = (next: When) => {
    if (next === 'finish') onChange({ mode: 'immediate', require_previous: true })
    else onChange({ mode: next, ...(when === 'finish' || next === 'immediate' ? { require_previous: false } : {}) })
  }
  const toggleRequired = (uuid: string) => {
    const on = rule.require_chapters
    onChange({ require_chapters: on.includes(uuid) ? on.filter((u) => u !== uuid) : [...on, uuid] })
  }
  const line = 'flex items-center justify-between gap-x-4 gap-y-2 py-2.5 first:pt-0 last:pb-0'
  const label = 'text-[13px] text-neutral-700'

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-neutral-600 max-sm:basis-full max-sm:ps-[60px]">
        <Pick<When>
          value={when}
          onChange={setWhen}
          label={t('dashboard.courses.schedule.mode.release_at', 'Release date')}
          options={[
            ['immediate', t('dashboard.courses.schedule.mode.immediate', 'Right away')],
            ['delay', t('dashboard.courses.schedule.mode.delay', 'After a delay')],
            ['date', t('dashboard.courses.schedule.mode.date', 'On a date')],
            ...(earlier.length ? ([['finish', t(`${P}.after`, 'After the one before')]] as [When, string][]) : []),
          ]}
        />
        {when === 'delay' && (
          <>
            <NumberInput
              value={rule.delay_days}
              min={0}
              max={MAX_DELAY_DAYS}
              onChange={(delay_days) => onChange({ delay_days })}
              aria-label={t('dashboard.courses.schedule.mode.delay_days', 'Days')}
            />
            <span className="max-sm:hidden">
              {anchor === 'enrollment'
                ? t('dashboard.courses.schedule.mode.days_after_enrollment', 'days after enrolling')
                : t('dashboard.courses.schedule.mode.days_after_start', 'days after the start date')}
            </span>
          </>
        )}
        {when === 'date' && (
          <input
            type="datetime-local"
            value={toLocalInput(rule.release_at)}
            onChange={(e) => onChange({ release_at: fromLocalInput(e.target.value) })}
            className={FIELD}
            aria-label={t('dashboard.courses.schedule.mode.release_at', 'Release date')}
          />
        )}
        <button
          type="button"
          data-testid="drip-more"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="h-8 rounded-lg px-2.5 text-[13px] font-medium text-neutral-500 transition-colors hover:bg-neutral-100 hover:text-neutral-900"
        >
          {t(`${P}.more`, 'More options')}
        </button>
      </div>
      {open && (
        <div className="basis-full divide-y divide-neutral-200/70 rounded-xl bg-neutral-50 px-4 py-3.5 sm:ms-[60px]" data-testid="drip-conditions">
          {earlier.length > 0 && when !== 'finish' && (
            <label className={`${line} cursor-pointer`}>
              <span className={label}>{t(`${P}.also_wait`, 'Also wait until they finish the chapter before')}</span>
              <Switch checked={rule.require_previous} onCheckedChange={(on) => onChange({ require_previous: on })} />
            </label>
          )}
          {/* With one chapter before it, the choices above already say it. */}
          {(earlier.length > 1 || rule.require_chapters.length > 0) && (
            <div className={`${line} flex-wrap`}>
              <span className={label}>{t('dashboard.courses.schedule.more.requires', 'Requires these chapters to be completed')}</span>
              <div className="flex flex-wrap gap-1.5">
                {earlier.map((c) => (
                  <PickChip key={c.chapter_uuid} on={rule.require_chapters.includes(c.chapter_uuid)} onClick={() => toggleRequired(c.chapter_uuid)}>
                    {c.name}
                  </PickChip>
                ))}
              </div>
            </div>
          )}
          <div className={`${line} flex-wrap`}>
            <span className={label}>{t('dashboard.courses.schedule.more.closes', 'Close it again')}</span>
            <span className="flex items-center gap-2 text-[13px] text-neutral-600">
              {rule.available_days ? (
                <>
                  <NumberInput
                    value={rule.available_days}
                    max={MAX_DELAY_DAYS}
                    onChange={(available_days) => onChange({ available_days })}
                    aria-label={t('dashboard.courses.schedule.more.closes_days', 'Days open')}
                  />
                  <span>{t('dashboard.courses.schedule.more.closes_after', 'days after it opens')}</span>
                </>
              ) : null}
              <Switch
                aria-label={t('dashboard.courses.schedule.more.closes', 'Close it again')}
                checked={!!rule.available_days}
                onCheckedChange={(on) => onChange({ available_days: on ? 7 : null })}
              />
            </span>
          </div>
        </div>
      )}
    </>
  )
}

// Why the schedule cannot be saved as is, or null. Checked by the header Save
// before anything is sent.
function scheduleError(
  value: { settings: DripSettings; chapters: ChapterRow[] },
  t: TFunction
): string | null {
  const { settings, chapters } = value
  if (!settings.enabled) return null
  if (settings.anchor === 'fixed_date' && !settings.start_date) {
    return t('dashboard.courses.schedule.errors.start_date', 'Pick the date the cohort starts.')
  }
  const missingDate = chapters.find((c) => c.rule.mode === 'date' && !c.rule.release_at)
  if (missingDate) {
    return t('dashboard.courses.schedule.errors.release_at', {
      defaultValue: 'Pick a release date for “{{name}}”.',
      name: missingDate.name,
    })
  }
  return null
}
