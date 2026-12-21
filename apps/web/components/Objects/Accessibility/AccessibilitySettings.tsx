'use client'

/*
 Every accessible mode setting (lib/a11y/preferences.ts) in one place. Used by
 the account's Accessibility section and by the quick dialog that the skip
 link, the header button, the user menu and the command palettes open.
*/

import React, { useId } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ArrowCounterClockwise,
  ArrowsOutSimple,
  Cursor,
  CursorClick,
  Eye,
  FilmSlate,
  HandPointing,
  Keyboard,
  Link as LinkIcon,
  PauseCircle,
  PersonArmsSpread,
  Rows,
  Sparkle,
  Subtitles,
  TextAa,
  TextAUnderline,
  CircleHalfTilt,
  Ruler,
} from '@phosphor-icons/react'
import { Panel, SegmentedControl, SettingRow, Button } from '@/design'
import { Switch } from '@components/ui/switch'
import { useAccessibility } from '@components/Contexts/AccessibilityContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import {
  RECOMMENDED_A11Y_PREFS,
  TEXT_SCALES,
  type A11yFont,
  type A11yPrefs,
  type TextScale,
} from '@/lib/a11y/preferences'

type BoolKey = {
  [K in keyof A11yPrefs]: A11yPrefs[K] extends boolean ? K : never
}[keyof A11yPrefs]

const FONT_FAMILY: Record<A11yFont, string | undefined> = {
  default: undefined,
  legible: 'var(--font-a11y-legible)',
  reading: 'var(--font-a11y-reading)',
}

function Toggle({ k, label, describedBy }: { k: BoolKey; label: string; describedBy?: string }) {
  const { prefs, setPrefs } = useAccessibility()
  // While the mode is off the switches show the saved setup, unlit, so the
  // reader sees what turning the mode on will bring back.
  return (
    <Switch
      checked={prefs[k]}
      onCheckedChange={(on) => setPrefs({ [k]: on } as Partial<A11yPrefs>)}
      aria-label={label}
      aria-describedby={describedBy}
      className={prefs.enabled ? '' : 'opacity-60'}
      data-testid={`a11y-${k}`}
    />
  )
}

function Row({
  k,
  icon,
  title,
  description,
}: {
  k: BoolKey
  icon: React.ReactNode
  title: string
  description: string
}) {
  const id = useId()
  return (
    <SettingRow
      icon={icon}
      title={title}
      description={<span id={id}>{description}</span>}
      control={<Toggle k={k} label={title} describedBy={id} />}
    />
  )
}

/** In the dialog the title is the h2, so sections are h3; on the account page (h1) they are h2. */
const HeadingLevel = React.createContext<'h2' | 'h3'>('h2')

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId()
  const level = React.useContext(HeadingLevel)
  const headingClass = 'px-1 text-sm font-semibold text-neutral-900'
  return (
    <section aria-labelledby={id} className="space-y-2">
      {level === 'h3' ? (
        <h3 id={id} className={headingClass}>
          {title}
        </h3>
      ) : (
        <h2 id={id} className={headingClass}>
          {title}
        </h2>
      )}
      <Panel padded>
        <div className="divide-y divide-neutral-100">{children}</div>
      </Panel>
    </section>
  )
}

export default function AccessibilitySettings({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation()
  const { prefs, setPrefs, setEnabled, reset } = useAccessibility()
  const session = useLHSession() as any
  const signedIn = session?.status === 'authenticated'
  const masterId = useId()
  const masterHintId = useId()

  const scaleLabel: Record<TextScale, string> = {
    100: t('accessibility.text_size_default'),
    112: t('accessibility.text_size_large'),
    125: t('accessibility.text_size_larger'),
    150: t('accessibility.text_size_largest'),
  }
  const fontLabel: Record<A11yFont, string> = {
    default: t('accessibility.font_default'),
    legible: t('accessibility.font_legible'),
    reading: t('accessibility.font_reading'),
  }

  return (
    <HeadingLevel.Provider value={compact ? 'h3' : 'h2'}>
    <div className={compact ? 'space-y-5' : 'space-y-6'} data-testid="a11y-settings">
      {/* The one switch. */}
      <Panel padded>
        <div className="flex items-start gap-4">
          <span
            aria-hidden="true"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-600"
          >
            <PersonArmsSpread size={22} weight="duotone" />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <label htmlFor={masterId} className="text-base font-semibold text-neutral-900">
                  {t('accessibility.mode')}
                </label>
                <p id={masterHintId} className="mt-0.5 text-sm text-neutral-500">
                  {t('accessibility.mode_hint')}
                </p>
              </div>
              <Switch
                id={masterId}
                checked={prefs.enabled}
                onCheckedChange={setEnabled}
                // Also named directly: some checkers only read <label for> on form fields.
                aria-label={t('accessibility.mode')}
                aria-describedby={masterHintId}
                data-testid="a11y-enabled"
              />
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                icon={<Sparkle size={14} weight="bold" />}
                onClick={() => setPrefs({ ...RECOMMENDED_A11Y_PREFS })}
                data-testid="a11y-recommended"
              >
                {t('accessibility.use_recommended')}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                icon={<ArrowCounterClockwise size={14} weight="bold" />}
                onClick={reset}
                data-testid="a11y-reset"
              >
                {t('accessibility.reset')}
              </Button>
              <span className="text-xs text-neutral-500" role="status" aria-live="polite">
                {prefs.enabled ? t('accessibility.status_on') : t('accessibility.status_off')}
                {' · '}
                {signedIn ? t('accessibility.saved_account') : t('accessibility.saved_browser')}
              </span>
            </div>
          </div>
        </div>
      </Panel>

      <Section title={t('accessibility.section_seeing')}>
        <SettingRow
          icon={<TextAa size={18} className="text-sky-600" />}
          title={t('accessibility.text_size')}
          description={t('accessibility.text_size_hint')}
          stackOnMobile
          control={
            <SegmentedControl<string>
              ariaLabel={t('accessibility.text_size')}
              value={String(prefs.enabled ? prefs.textScale : 100)}
              onChange={(v) => setPrefs({ textScale: Number(v) as TextScale })}
              options={TEXT_SCALES.map((s) => ({
                key: String(s),
                label: <span title={scaleLabel[s]}>{`${s === 112 ? 112.5 : s}%`}</span>,
              }))}
            />
          }
        />
        <Row
          k="highContrast"
          icon={<CircleHalfTilt size={18} className="text-neutral-700" />}
          title={t('accessibility.high_contrast')}
          description={t('accessibility.high_contrast_hint')}
        />
        <SettingRow
          icon={<TextAUnderline size={18} className="text-cyan-600" />}
          title={t('accessibility.font')}
          description={t('accessibility.font_hint')}
          stackOnMobile
          control={
            <SegmentedControl<A11yFont>
              ariaLabel={t('accessibility.font')}
              value={prefs.enabled ? prefs.font : 'default'}
              onChange={(v) => setPrefs({ font: v })}
              options={(['default', 'legible', 'reading'] as A11yFont[]).map((f) => ({
                key: f,
                label: <span style={{ fontFamily: FONT_FAMILY[f] }}>{fontLabel[f]}</span>,
              }))}
            />
          }
        />
        <Row
          k="underlineLinks"
          icon={<LinkIcon size={18} className="text-blue-600" />}
          title={t('accessibility.underline_links')}
          description={t('accessibility.underline_links_hint')}
        />
        <Row
          k="largeCursor"
          icon={<Cursor size={18} className="text-neutral-700" />}
          title={t('accessibility.large_cursor')}
          description={t('accessibility.large_cursor_hint')}
        />
      </Section>

      <Section title={t('accessibility.section_reading')}>
        <Row
          k="textSpacing"
          icon={<Rows size={18} className="text-emerald-600" />}
          title={t('accessibility.text_spacing')}
          description={t('accessibility.text_spacing_hint')}
        />
        <Row
          k="readingGuide"
          icon={<Ruler size={18} className="text-amber-600" />}
          title={t('accessibility.reading_guide')}
          description={t('accessibility.reading_guide_hint')}
        />
      </Section>

      <Section title={t('accessibility.section_motion')}>
        <Row
          k="reduceMotion"
          icon={<PauseCircle size={18} className="text-rose-600" />}
          title={t('accessibility.reduce_motion')}
          description={t('accessibility.reduce_motion_hint')}
        />
        <Row
          k="captions"
          icon={<Subtitles size={18} className="text-indigo-600" />}
          title={t('accessibility.captions')}
          description={t('accessibility.captions_hint')}
        />
        <Row
          k="stopAutoplay"
          icon={<FilmSlate size={18} className="text-orange-600" />}
          title={t('accessibility.stop_autoplay')}
          description={t('accessibility.stop_autoplay_hint')}
        />
      </Section>

      <Section title={t('accessibility.section_input')}>
        <Row
          k="strongFocus"
          icon={<Eye size={18} className="text-sky-600" />}
          title={t('accessibility.strong_focus')}
          description={t('accessibility.strong_focus_hint')}
        />
        <Row
          k="largeTargets"
          icon={<HandPointing size={18} className="text-teal-600" />}
          title={t('accessibility.large_targets')}
          description={t('accessibility.large_targets_hint')}
        />
        <Row
          k="disableSingleKeyShortcuts"
          icon={<Keyboard size={18} className="text-neutral-700" />}
          title={t('accessibility.single_key_off')}
          description={t('accessibility.single_key_off_hint')}
        />
      </Section>

      <div className="flex items-start gap-3 rounded-2xl bg-neutral-100/70 px-4 py-3 text-xs text-neutral-600">
        <ArrowsOutSimple size={16} className="mt-0.5 shrink-0 text-neutral-500" aria-hidden="true" />
        <p>{t('accessibility.zoom_tip')}</p>
      </div>
      {!compact && (
        <div className="flex items-start gap-3 rounded-2xl bg-neutral-100/70 px-4 py-3 text-xs text-neutral-600">
          <CursorClick size={16} className="mt-0.5 shrink-0 text-neutral-500" aria-hidden="true" />
          <p>{t('accessibility.keyboard_tip')}</p>
        </div>
      )}
    </div>
    </HeadingLevel.Provider>
  )
}
