'use client'
import React from 'react'
import { createPortal } from 'react-dom'
import type { Editor } from '@tiptap/core'
import { NodeSelection, TextSelection } from '@tiptap/pm/state'
import { useTranslation } from 'react-i18next'
import { CheckCircle, Crosshair, Info, PersonArmsSpread, Warning, WarningCircle, X } from '@phosphor-icons/react'
import { toast } from 'react-hot-toast'
import ToolTip from '@components/Objects/StyledElements/Tooltip/Tooltip'
import { announce } from '@/lib/a11y/announce'
import { A11Y_SLOT_ID } from '../Header/EditorHeaderControls'
import { HBADGE, HICON } from '../Header/headerStyles'
import { useExclusivePanel, useHeaderSlot } from '../Header/sidePanels'
import { checkDocument, countProblems, RULES, type A11yIssue, type IssueCode, type IssueSeverity } from './a11yChecks'
import { fixIssue, oneClickFix, type FixInput } from './a11yFixes'

/*
 The editor's accessibility check: a header button with the number of problems
 on the page, and a panel that lists them, shows each one on the page and
 fixes what can be fixed from there. Everything comes from the page itself
 (a11yChecks.ts), so it follows edits, other people's included.
*/

const SETTLE_MS = 400

const SECTIONS: { severity: IssueSeverity; title: string; icon: React.ReactNode }[] = [
  { severity: 'error', title: 'must_fix', icon: <WarningCircle size={15} weight="fill" className="text-red-600" /> },
  { severity: 'warning', title: 'should_fix', icon: <Warning size={15} weight="fill" className="text-amber-600" /> },
  { severity: 'review', title: 'check_yourself', icon: <Info size={15} weight="fill" className="text-sky-600" /> },
]

const BUTTON =
  'inline-flex min-h-7 items-center gap-1 rounded-lg bg-white px-2 py-1 text-start text-[12px] font-medium text-neutral-700 ring-1 ring-inset ring-neutral-200 transition-colors hover:bg-neutral-100 hover:text-neutral-900 disabled:opacity-50'

function useIssues(editor: Editor): A11yIssue[] {
  const [issues, setIssues] = React.useState<A11yIssue[]>([])
  React.useEffect(() => {
    let timer = 0
    const run = () => {
      if (!editor.isDestroyed) setIssues(checkDocument(editor.state.doc))
    }
    const schedule = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(run, SETTLE_MS)
    }
    run()
    editor.on('update', schedule)
    return () => {
      editor.off('update', schedule)
      window.clearTimeout(timer)
    }
  }, [editor])
  return issues
}

/** Selects what an issue is about, opens the toggle it hides in and scrolls to it. */
function showOnPage(editor: Editor, issue: A11yIssue) {
  const { state, view } = editor
  if (issue.pos >= state.doc.content.size) return
  const node = state.doc.nodeAt(issue.pos)
  if (!node) return
  const selection =
    issue.to !== undefined && node.isText
      ? TextSelection.create(state.doc, issue.pos, Math.min(issue.to, state.doc.content.size))
      : node.isAtom && NodeSelection.isSelectable(node)
        ? NodeSelection.create(state.doc, issue.pos)
        : TextSelection.near(state.doc.resolve(issue.pos + 1))
  view.dispatch(state.tr.setSelection(selection))
  view.focus()

  // A tab or a toggle may have to open first.
  window.setTimeout(() => {
    if (editor.isDestroyed) return
    const found = node.isText ? view.domAtPos(issue.pos).node : view.nodeDOM(issue.pos)
    const el = (found?.nodeType === 3 ? found.parentElement : found) as HTMLElement | null
    if (!el) return
    for (let body = el.closest('.lh-toggle-body.hidden'); body; body = body.parentElement?.closest('.lh-toggle-body.hidden') ?? null) {
      document.querySelector<HTMLElement>(`[aria-controls="${body.id}"]`)?.click()
    }
    requestAnimationFrame(() => {
      const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      el.scrollIntoView({ block: 'center', behavior: calm ? 'auto' : 'smooth' })
      el.animate?.(
        [
          { outline: '3px solid #f59e0b', outlineOffset: '4px' },
          { outline: '3px solid #f59e0b', outlineOffset: '4px', offset: 0.8 },
          { outline: '3px solid transparent', outlineOffset: '4px' },
        ],
        { duration: 2200 }
      )
    })
  }, 60)
}

export default function AccessibilityChecker({ editor }: { editor: Editor }) {
  const { t } = useTranslation()
  const issues = useIssues(editor)
  const [open, setOpen] = React.useState(false)
  const slot = useHeaderSlot(A11Y_SLOT_ID)
  const toggleRef = React.useRef<HTMLButtonElement>(null)
  useExclusivePanel('accessibility', open, () => setOpen(false))

  const count = countProblems(issues)
  const label = count ? t('editor.a11y_check.title_count', { number: count }) : t('editor.a11y_check.title')
  const close = React.useCallback(() => {
    setOpen(false)
    toggleRef.current?.focus()
  }, [])

  return (
    <>
      {slot &&
        createPortal(
          <ToolTip content={label} side="bottom">
            <button
              ref={toggleRef}
              type="button"
              onClick={() => setOpen((o) => !o)}
              aria-expanded={open}
              aria-label={label}
              data-testid="a11y-checker-toggle"
              className={HICON}
            >
              <PersonArmsSpread size={16} />
              {count > 0 && <span className={HBADGE}>{count}</span>}
            </button>
          </ToolTip>,
          slot
        )}
      {open && <CheckerPanel editor={editor} issues={issues} onClose={close} onLeave={() => setOpen(false)} />}
    </>
  )
}

function CheckerPanel({ editor, issues, onClose, onLeave }: { editor: Editor; issues: A11yIssue[]; onClose: () => void; onLeave: () => void }) {
  const { t } = useTranslation()
  const headingRef = React.useRef<HTMLHeadingElement>(null)
  const listRef = React.useRef<HTMLDivElement>(null)

  React.useEffect(() => {
    headingRef.current?.focus()
  }, [])

  const show = (issue: A11yIssue) => {
    // On a phone the panel covers the page.
    if (window.matchMedia('(max-width: 639px)').matches) onLeave()
    showOnPage(editor, issue)
  }

  const fix = (issue: A11yIssue, input?: FixInput) => {
    const tr = fixIssue(editor.state, issue.id, input)
    if (!tr) {
      toast.error(t('editor.a11y_check.changed'))
      return
    }
    const rows = () => Array.from(listRef.current?.querySelectorAll<HTMLElement>('[data-issue]') ?? [])
    const at = rows().findIndex((row) => row.dataset.issue === issue.id)
    editor.view.dispatch(tr)
    announce(t('editor.a11y_check.fixed', { number: checkDocument(editor.state.doc).length }))
    // The fixed entry goes away with its button, so focus moves to the one that takes its place.
    window.setTimeout(() => {
      const left = rows()
      ;(left[Math.min(Math.max(at, 0), left.length - 1)] ?? headingRef.current)?.focus()
    }, SETTLE_MS + 60)
  }

  return createPortal(
    <aside
      aria-label={t('editor.a11y_check.title')}
      data-testid="a11y-checker-panel"
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !e.defaultPrevented) onClose()
      }}
      className="fixed inset-x-0 bottom-0 z-[136] flex max-h-[75vh] flex-col rounded-t-2xl bg-neutral-50 shadow-lh-floating ring-1 ring-black/5 sm:inset-x-auto sm:end-4 sm:top-[150px] sm:bottom-4 sm:max-h-none sm:w-[360px] sm:rounded-2xl"
    >
      <div className="flex items-center gap-2 border-b border-neutral-200/70 px-4 py-3">
        <PersonArmsSpread size={16} aria-hidden className="shrink-0 text-neutral-500" />
        <h2 ref={headingRef} tabIndex={-1} className="min-w-0 truncate text-[14px] font-semibold text-neutral-900 outline-none">
          {t('editor.a11y_check.title')}
        </h2>
        <button
          type="button"
          onClick={onClose}
          aria-label={t('editor.a11y_check.close')}
          className="ms-auto shrink-0 rounded-md p-1.5 text-neutral-500 hover:bg-neutral-200/60 hover:text-neutral-700"
        >
          <X size={15} />
        </button>
      </div>

      <div ref={listRef} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4">
        {issues.length === 0 && (
          <div className="flex flex-col items-center px-4 py-8 text-center">
            <CheckCircle size={26} weight="fill" aria-hidden className="text-green-600" />
            <p className="mt-2 text-[13px] font-semibold text-neutral-800">{t('editor.a11y_check.none')}</p>
          </div>
        )}
        {SECTIONS.map(({ severity, title, icon }) => {
          const found = issues.filter((i) => i.severity === severity)
          if (!found.length) return null
          const codes = (Object.keys(RULES) as IssueCode[]).filter((code) => found.some((i) => i.code === code))
          return (
            <section key={severity}>
              <h3 className="flex items-center gap-1.5 text-[13px] font-semibold text-neutral-900">
                {icon}
                {t(`editor.a11y_check.${title}`)}
                <span className="font-medium text-neutral-500 tabular-nums">{found.length}</span>
              </h3>
              <div className="mt-2 space-y-2">
                {codes.map((code) => (
                  <div key={code} className="rounded-xl bg-white p-3 ring-1 ring-neutral-200/80">
                    <h4 className="text-[13px] font-medium text-neutral-900">{t(`editor.a11y_check.rules.${code}.title`)}</h4>
                    <p className="mt-0.5 text-[12px] leading-relaxed text-neutral-600">{t(`editor.a11y_check.rules.${code}.why`)}</p>
                    <ul className="mt-2 divide-y divide-neutral-100">
                      {found
                        .filter((i) => i.code === code)
                        .map((issue, i) => (
                          <IssueRow
                            key={`${issue.id}:${issue.value ?? ''}`}
                            issue={issue}
                            name={issue.snippet || t('editor.a11y_check.item', { number: i + 1 })}
                            editable={editor.isEditable}
                            onShow={() => show(issue)}
                            onFix={(input) => fix(issue, input)}
                          />
                        ))}
                    </ul>
                  </div>
                ))}
              </div>
            </section>
          )
        })}
      </div>

      <p className="border-t border-neutral-200/70 px-4 py-2.5 text-[12px] leading-relaxed text-neutral-600">{t('editor.a11y_check.limits')}</p>
    </aside>,
    document.body
  )
}

/** The label of the box an answer is typed in. */
function fieldLabel(issue: A11yIssue): string {
  if (issue.field?.attr === 'text') return 'field_text'
  return issue.code === 'image_no_alt' || issue.code === 'alt_weak' ? 'field_alt' : 'field_title'
}

function IssueRow({
  issue,
  name,
  editable,
  onShow,
  onFix,
}: {
  issue: A11yIssue
  name: string
  editable: boolean
  onShow: () => void
  onFix: (_input?: FixInput) => void
}) {
  const { t } = useTranslation()
  const [draft, setDraft] = React.useState(issue.value ?? '')
  const value = draft.trim()
  // Buttons repeat down the list, so each one says which problem it is for.
  const named = (action: string) => `${action}: ${name}`

  const fixKey = oneClickFix(issue)
  const oneClick = fixKey ? t(`editor.a11y_check.fixes.${fixKey}`, { level: issue.level }) : ''

  return (
    <li data-issue={issue.id} tabIndex={-1} aria-label={name} className="py-2 outline-none first:pt-0 last:pb-0 focus-visible:ring-2 focus-visible:ring-neutral-900">
      <p dir="auto" className="truncate text-[12px] font-medium text-neutral-800" title={name}>
        {name}
      </p>
      {editable && issue.field && (
        <form
          className="mt-1.5 flex gap-1.5"
          onSubmit={(e) => {
            e.preventDefault()
            if (value && value !== issue.value) onFix({ value })
          }}
        >
          <input
            dir="auto"
            value={draft}
            maxLength={500}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={t(`editor.a11y_check.${fieldLabel(issue)}`)}
            aria-label={named(t(`editor.a11y_check.${fieldLabel(issue)}`))}
            className="h-8 min-w-0 flex-1 rounded-lg bg-white px-2 text-[12px] text-neutral-900 ring-1 ring-inset ring-neutral-300 placeholder:text-neutral-500 focus:outline-none focus:ring-2 focus:ring-neutral-900"
          />
          <button type="submit" disabled={!value || value === issue.value} aria-label={named(t('editor.a11y_check.save'))} className={BUTTON}>
            {t('editor.a11y_check.save')}
          </button>
        </form>
      )}
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        <button type="button" onClick={onShow} aria-label={named(t('editor.a11y_check.show'))} className={BUTTON}>
          <Crosshair size={13} aria-hidden />
          {t('editor.a11y_check.show')}
        </button>
        {editable && oneClick && (
          <button type="button" onClick={() => onFix()} aria-label={named(oneClick)} className={BUTTON}>
            {oneClick}
          </button>
        )}
        {editable && issue.field?.attr === 'alt' && issue.code === 'image_no_alt' && (
          <button type="button" onClick={() => onFix({ decorative: true })} aria-label={named(t('editor.blocks_v2.decorative'))} className={BUTTON}>
            {t('editor.blocks_v2.decorative')}
          </button>
        )}
        {editable && issue.source && (
          <button type="button" onClick={() => onFix({ checked: true })} aria-label={named(t('editor.a11y_check.mark_checked'))} className={BUTTON}>
            {t('editor.a11y_check.mark_checked')}
          </button>
        )}
      </div>
    </li>
  )
}
