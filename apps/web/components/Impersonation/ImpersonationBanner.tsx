'use client'

import React, { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowSquareOut, CaretDown, ChatCircleText, Check, DotsSixVertical, Eye, MagnifyingGlass, SignOut, UserSwitch, UsersThree } from '@phosphor-icons/react'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import {
  IMPERSONATION_CHANNEL,
  IMPERSONATION_ENDED_EVENT,
  IMPERSONATION_MOVED_EVENT,
  IMPERSONATION_REFUSED_EVENT,
  IMPERSONATION_END_REASONS,
  broadcastImpersonationEnded,
  broadcastImpersonationStarted,
  consoleUrl,
  endedNoticeKey,
  fetchImpersonationTargets,
  impersonationConfirmedHere,
  isPlatformContext,
  normalizeEndReason,
  orgHomeUrl,
  setActiveImpersonation,
  switchImpersonation,
  takeEarlyImpersonationEnd,
  type ImpersonationEndReason,
  type ImpersonationMove,
  type ImpersonationSession,
  type ImpersonationSwitch,
  type ImpersonationTargets,
} from '@/lib/auth/impersonation'
import { readDocumentCookie } from '@/lib/cookies'
import { enterUrl } from '@/lib/auth/impersonationEntry'
import {
  DEFAULT_BAR_POSITION,
  nudgeBarPosition,
  positionFromPoint,
  readBarPosition,
  saveBarPosition,
  type BarPosition,
} from '@/lib/auth/impersonationBarPosition'

// The badge every page shows while impersonating, and its control center:
// "Viewing as Lea Fontaine · Admin · End". Clicking it opens a small menu to
// switch to another member or a role, flip read-only or messaging, and end.
// It sits on top of everything (z-max), takes no layout space, and only its
// own pixels catch the pointer. The grip at its start moves it: drag it to
// another corner or edge (it snaps to top/bottom and start/middle/end), or
// focus it and use the arrow keys. The spot is kept per browser.

const STATUS_POLL_MS = 30_000
// How long the "why it ended" note stays up.
const RETURNED_NOTE_MS = 8_000
// Pixels the grip has to travel before a press counts as a drag.
const DRAG_THRESHOLD_PX = 4

const isRtl = () => typeof document !== 'undefined' && document.documentElement.dir === 'rtl'

function readCookie(name: string): string | null {
  const raw = readDocumentCookie().split('; ').find((c) => c.startsWith(`${name}=`))?.split('=')[1]
  return raw ? decodeURIComponent(raw) : null
}

function Toggle({ on, onClick, disabled, label, icon }: { on: boolean; onClick: () => void; disabled?: boolean; label: string; icon: React.ReactNode }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      onClick={onClick}
      disabled={disabled}
      className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-start text-[13px] text-neutral-800 outline-none hover:bg-neutral-100 focus-visible:ring-2 focus-visible:ring-amber-400 disabled:cursor-not-allowed disabled:opacity-40"
    >
      <span className="shrink-0 text-neutral-500">{icon}</span>
      <span className="min-w-0 flex-1">{label}</span>
      <span className={`relative inline-flex h-4 w-7 shrink-0 items-center rounded-full transition-colors ${on ? 'bg-amber-500' : 'bg-neutral-300'}`}>
        <span className={`absolute h-3 w-3 rounded-full bg-white shadow transition-[inset-inline-start] ${on ? 'start-3.5' : 'start-0.5'}`} />
      </span>
    </button>
  )
}

export default function ImpersonationBanner() {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const fromSession: ImpersonationSession | null = session?.data?.impersonation ?? null
  const [platform, setPlatform] = useState(true)
  const [returned, setReturned] = useState<ImpersonationEndReason | null>(null)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [targets, setTargets] = useState<ImpersonationTargets | null>(null)
  // The session this tab ran on was replaced by another one (another org,
  // or a new one from the console). The tab stops and asks; it never just
  // carries on as the new member.
  const [moved, setMoved] = useState<ImpersonationMove | null>(null)
  const endingRef = useRef(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<BarPosition>(DEFAULT_BAR_POSITION)
  const dragStart = useRef<{ x: number; y: number; id: number } | null>(null)
  const [drag, setDrag] = useState<{ dx: number; dy: number } | null>(null)

  useEffect(() => {
    setPos(readBarPosition())
  }, [])

  const place = useCallback((next: BarPosition) => {
    setPos(next)
    saveBarPosition(next)
  }, [])

  const onGripDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return
    try {
      // Keeps the moves coming when the pointer leaves the grip.
      e.currentTarget.setPointerCapture(e.pointerId)
    } catch {
      /* not an active pointer (synthetic events): moves still arrive while over it */
    }
    dragStart.current = { x: e.clientX, y: e.clientY, id: e.pointerId }
    setOpen(false)
  }
  const onGripMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    const start = dragStart.current
    if (!start || start.id !== e.pointerId) return
    setDrag({ dx: e.clientX - start.x, dy: e.clientY - start.y })
  }
  const onGripUp = (e: React.PointerEvent<HTMLButtonElement>) => {
    const start = dragStart.current
    if (!start || start.id !== e.pointerId) return
    dragStart.current = null
    setDrag(null)
    if (Math.abs(e.clientX - start.x) + Math.abs(e.clientY - start.y) < DRAG_THRESHOLD_PX) return
    place(positionFromPoint(e.clientX, e.clientY, window.innerWidth, window.innerHeight, isRtl()))
  }
  const onGripCancel = () => {
    dragStart.current = null
    setDrag(null)
  }
  const onGripKey = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    const next = nudgeBarPosition(pos, e.key, isRtl())
    if (!next) return
    e.preventDefault()
    place(next)
  }

  useEffect(() => {
    setPlatform(isPlatformContext())
    // Back in the console (or an admin's dashboard) after a session ended:
    // say why once, tidy the URL.
    const url = new URL(window.location.href)
    const reason = url.searchParams.get('impersonation')
    if (reason && (IMPERSONATION_END_REASONS as readonly string[]).includes(reason)) {
      setReturned(reason as ImpersonationEndReason)
      url.searchParams.delete('impersonation')
      window.history.replaceState(window.history.state, '', url.toString())
      const id = window.setTimeout(() => setReturned(null), RETURNED_NOTE_MS)
      return () => window.clearTimeout(id)
    }
  }, [])

  const imp = platform ? null : fromSession
  useEffect(() => {
    setActiveImpersonation(imp)
  }, [imp])

  const impSid = imp?.session_uuid ?? null
  const finish = useCallback(
    async (reason: ImpersonationEndReason) => {
      if (endingRef.current) return
      endingRef.current = true
      setBusy(true)
      let returnUrl = imp?.return_url ?? null
      // Replaced by a session opened in another tab: the cookie now holds
      // that one, so leave it (and it) alone.
      if (reason !== 'replaced') {
        try {
          const res = await fetch(`/api/auth/impersonation${impSid ? `?sid=${encodeURIComponent(impSid)}` : ''}`, { method: 'DELETE', credentials: 'include' })
          const body = await res.json().catch(() => ({}))
          // Moved to another org meanwhile: that session stays, this tab says so.
          if (body?.moved) {
            endingRef.current = false
            setBusy(false)
            setMoved({ sessionId: body.session_id ?? null, orgSlug: body.org_slug ?? null })
            return
          }
          returnUrl = body?.return_url || returnUrl
        } catch {
          /* the cookie is cleared server-side on the next call anyway */
        }
      }
      setActiveImpersonation(null)
      broadcastImpersonationEnded(impSid ?? undefined, reason)
      // An admin's "view as" goes back to where it started in the org's own
      // dashboard; platform support access goes back to the console.
      const target =
        imp?.scope === 'org'
          ? returnUrl && /^\/dash(\/|\?|$)/.test(returnUrl) && !returnUrl.startsWith('//')
            ? returnUrl
            : '/dash/users/settings/users'
          : consoleUrl(returnUrl, readCookie('LH_frontend_domain'))
      const sep = target.includes('?') ? '&' : '?'
      // A full navigation on purpose: the console must start from its own
      // session, not this tab's in-memory impersonation state.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign(`${target}${sep}impersonation=${reason}`)
    },
    [imp?.return_url, impSid, imp?.scope],
  )

  const doSwitch = useCallback(async (body: ImpersonationSwitch) => {
    setBusy(true)
    const res = await switchImpersonation(body)
    if (!res.ok) {
      setBusy(false)
      setNotice(res.message || t('impersonation.switch_failed'))
      return
    }
    // The page re-renders as the new member from a clean slate.
    window.location.reload()
  }, [t])

  // Ended on the server before this tab even had the session (the cap, or
  // revoked while it was closed): back to the console, never signed out.
  // Only a tab the server confirmed was impersonating goes back: anywhere else
  // an "ended" signal (a spent cookie, a stale reply) leaves the page alone.
  useEffect(() => {
    if (platform) return
    const early = takeEarlyImpersonationEnd()
    if (early && !imp && impersonationConfirmedHere()) {
      // Off the effect's own pass: finish() sets state before it navigates.
      queueMicrotask(() => void finish(normalizeEndReason(early, 'revoked')))
      return
    }
    if (imp) return
    const onEnded = (e: Event) => {
      if (!impersonationConfirmedHere()) return
      void finish(normalizeEndReason((e as CustomEvent<{ reason?: string }>).detail?.reason, 'revoked'))
    }
    window.addEventListener(IMPERSONATION_ENDED_EVENT, onEnded)
    return () => window.removeEventListener(IMPERSONATION_ENDED_EVENT, onEnded)
  }, [platform, imp, finish])

  // Ended or moved elsewhere: another tab, the console (revoke), the API
  // (401/410). The cookie is shared by every tab, so a session started for
  // another org replaces this one: the status then names a different session.
  useEffect(() => {
    if (!imp) return
    let live = true
    const check = async (): Promise<'same' | 'moved' | 'ended' | 'unknown'> => {
      try {
        const res = await fetch('/api/auth/impersonation', { credentials: 'include', cache: 'no-store' })
        const body = await res.json()
        if (!live) return 'unknown'
        if (body?.active === false) {
          void finish(normalizeEndReason(body.reason, 'revoked'))
          return 'ended'
        }
        const now = body?.session
        if (body?.active && now?.session_uuid && now.session_uuid !== imp.session_uuid) {
          setMoved({ sessionId: now.session_uuid, orgSlug: now.org?.slug ?? null, orgName: now.org?.name ?? null, targetLabel: now.target?.label ?? null })
          return 'moved'
        }
        return body?.active ? 'same' : 'unknown'
      } catch {
        return 'unknown' /* offline: try again */
      }
    }
    const onEnded = async (e: Event) => {
      const reason = normalizeEndReason((e as CustomEvent<{ reason?: string }>).detail?.reason, 'revoked')
      // Whatever the signal (replaced, a refused or expired token), look at
      // the session the browser holds first: moved to another org shows the
      // card, and an end the check already saw is handled there.
      const now = await check()
      if (now === 'moved' || now === 'ended') return
      void finish(reason)
    }
    const onMoved = (e: Event) => {
      const detail = (e as CustomEvent<ImpersonationMove>).detail
      if (detail?.sessionId && detail.sessionId === imp.session_uuid) return
      setMoved((prev) => prev ?? detail ?? { sessionId: null, orgSlug: null })
      void check()
    }
    window.addEventListener(IMPERSONATION_ENDED_EVENT, onEnded)
    window.addEventListener(IMPERSONATION_MOVED_EVENT, onMoved)
    let bc: BroadcastChannel | null = null
    try {
      bc = new BroadcastChannel(IMPERSONATION_CHANNEL)
      bc.onmessage = (e) => {
        if (e.data?.type === 'ended' && (!e.data.session_uuid || e.data.session_uuid === imp.session_uuid)) {
          void finish(normalizeEndReason(e.data.reason, 'revoked'))
        } else if (e.data?.type === 'started' && e.data.session_uuid && e.data.session_uuid !== imp.session_uuid) {
          setMoved({ sessionId: e.data.session_uuid, orgSlug: e.data.org_slug ?? null, orgName: e.data.org_name ?? null, targetLabel: e.data.target_label ?? null })
        }
      }
    } catch {
      bc = null
    }
    // Tell the other tabs this one runs on this session now.
    broadcastImpersonationStarted(imp)
    // The poll notices an end or a move elsewhere (and why), including the
    // person who opened the session signing out; coming back to the tab
    // checks at once.
    const poll = window.setInterval(() => void check(), STATUS_POLL_MS)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void check()
    }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', onVisible)
    return () => {
      live = false
      window.removeEventListener(IMPERSONATION_ENDED_EVENT, onEnded)
      window.removeEventListener(IMPERSONATION_MOVED_EVENT, onMoved)
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('focus', onVisible)
      window.clearInterval(poll)
      bc?.close()
    }
  }, [imp, finish])

  // A refused write: say so right under the badge.
  useEffect(() => {
    if (!imp) return
    const onRefused = (e: Event) => {
      const code = (e as CustomEvent<{ code?: string }>).detail?.code
      const key =
        code === 'IMPERSONATION_READ_ONLY'
          ? 'impersonation.refused_read_only'
          : code === 'IMPERSONATION_MESSAGING_BLOCKED'
            ? 'impersonation.refused_messaging'
            : code === 'IMPERSONATION_PRIVATE'
              ? 'impersonation.refused_private'
              : code === 'IMPERSONATION_WRONG_ORG'
              ? 'impersonation.refused_wrong_org'
              : 'impersonation.refused_denied'
      setNotice(t(key))
    }
    window.addEventListener(IMPERSONATION_REFUSED_EVENT, onRefused)
    return () => window.removeEventListener(IMPERSONATION_REFUSED_EVENT, onRefused)
  }, [imp, t])
  useEffect(() => {
    if (!notice) return
    const id = window.setTimeout(() => setNotice(null), 4500)
    return () => window.clearTimeout(id)
  }, [notice])

  // The switcher's member search.
  useEffect(() => {
    if (!open || !imp) return
    let live = true
    const id = window.setTimeout(async () => {
      const data = await fetchImpersonationTargets(query.trim())
      if (live) setTargets(data)
    }, 200)
    return () => {
      live = false
      window.clearTimeout(id)
    }
  }, [open, query, imp])

  // Close on outside click / Escape.
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  if (!imp) {
    if (!returned) return null
    return (
      <div className="pointer-events-none fixed inset-x-0 top-1.5 flex justify-center px-4" style={{ zIndex: 'var(--z-max)' as any }}>
        <div
          role="status"
          data-testid="impersonation-returned"
          className="pointer-events-auto flex items-center gap-2 rounded-full bg-neutral-950/95 px-3 py-1.5 text-[12.5px] font-medium text-white shadow-lg ring-1 ring-white/15"
        >
          <UserSwitch size={14} weight="bold" className="text-amber-400" />
          {t(endedNoticeKey(returned, platform))}
        </div>
      </div>
    )
  }

  const orgView = imp.scope === 'org'
  const readOnly = orgView || imp.mode !== 'full'
  const isPreview = imp.target?.kind === 'role' && !imp.target.stand_in
  const roleLabel = imp.target?.role_label ?? ''
  const name = imp.target?.label ?? ''
  const members = (targets?.members ?? []).filter((m) => !(imp.target.kind === 'user' && m.user_id === imp.target.user_id))

  return (
    <div
      ref={rootRef}
      data-testid="impersonation-banner"
      data-position={`${pos.v}-${pos.h}`}
      // At the bottom the column runs upward, so the menu and notes open
      // above the bar instead of off the screen.
      className={`pointer-events-none fixed inset-x-0 flex gap-1.5 px-4 ${
        pos.v === 'top' ? 'top-1.5 flex-col' : 'bottom-1.5 flex-col-reverse'
      } ${pos.h === 'start' ? 'items-start' : pos.h === 'end' ? 'items-end' : 'items-center'}`}
      style={{ zIndex: 'var(--z-max)' as any }}
    >
      <div
        role="status"
        aria-live="polite"
        className={`pointer-events-auto flex max-w-full items-center gap-1 rounded-full bg-neutral-950/95 p-1 pe-1.5 text-white ring-1 ring-white/15 backdrop-blur ${
          drag ? 'shadow-[0_12px_36px_rgba(0,0,0,0.4)]' : 'shadow-[0_6px_24px_rgba(0,0,0,0.28)]'
        }`}
        style={drag ? { transform: `translate(${drag.dx}px, ${drag.dy}px)` } : undefined}
      >
        <button
          type="button"
          aria-label={t('impersonation.move')}
          title={t('impersonation.move')}
          onPointerDown={onGripDown}
          onPointerMove={onGripMove}
          onPointerUp={onGripUp}
          onPointerCancel={onGripCancel}
          onKeyDown={onGripKey}
          data-testid="impersonation-move"
          className={`grid h-7 w-4 shrink-0 touch-none place-items-center rounded-full text-white/40 outline-none hover:text-white/80 focus-visible:ring-2 focus-visible:ring-amber-400 ${
            drag ? 'cursor-grabbing text-white/80' : 'cursor-grab'
          }`}
        >
          <DotsSixVertical size={14} weight="bold" />
        </button>
        <button
          type="button"
          // An admin's "view as" has nothing to switch: the badge only shows who.
          onClick={orgView ? undefined : () => setOpen((v) => !v)}
          aria-expanded={orgView ? undefined : open}
          aria-haspopup={orgView ? undefined : 'menu'}
          aria-label={orgView ? undefined : t('impersonation.menu')}
          className="flex h-7 min-w-0 items-center gap-2 rounded-full ps-0.5 pe-2 text-[12.5px] leading-none outline-none hover:bg-white/10 focus-visible:ring-2 focus-visible:ring-amber-400"
        >
          <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-amber-400 text-neutral-950">
            <UserSwitch size={14} weight="bold" />
          </span>
          <span className="hidden shrink-0 text-white/70 sm:inline">{t('impersonation.viewing_as')}</span>
          <span className="min-w-0 max-w-[10rem] truncate font-semibold sm:max-w-[16rem]" data-testid="impersonation-target">
            {name}
          </span>
          {roleLabel && !isPreview && <span className="hidden shrink-0 text-white/70 md:inline">· {roleLabel}</span>}
          {imp.org?.name && (
            <span className="hidden min-w-0 max-w-[12rem] truncate text-white/70 lg:inline" data-testid="impersonation-org">
              · {imp.org.name}
            </span>
          )}
          {readOnly && (
            <span
              className="inline-flex shrink-0 items-center gap-1 rounded-full bg-sky-400/20 px-1.5 py-0.5 text-[11px] font-semibold text-sky-200"
              data-testid="impersonation-mode"
            >
              <Eye size={11} weight="bold" />
              <span className="hidden sm:inline">{t('impersonation.read_only')}</span>
            </span>
          )}
          {!orgView && <CaretDown size={11} className={`shrink-0 opacity-60 transition-transform ${open !== (pos.v === 'bottom') ? 'rotate-180' : ''}`} />}
        </button>
        <button
          type="button"
          onClick={() => void finish('ended')}
          disabled={busy}
          data-testid="impersonation-end"
          className="inline-flex h-7 shrink-0 items-center rounded-full bg-white/10 px-3 text-[12px] font-semibold leading-none text-white outline-none ring-1 ring-inset ring-white/15 transition-colors hover:bg-white hover:text-neutral-900 focus-visible:ring-2 focus-visible:ring-amber-400 disabled:opacity-60"
        >
          {t('impersonation.end')}
        </button>
      </div>

      {moved && <MovedCard imp={imp} moved={moved} />}

      {notice && !open && (
        <div
          role="alert"
          data-testid="impersonation-notice"
          className="pointer-events-auto max-w-sm rounded-xl bg-amber-50 px-3 py-2 text-center text-[12.5px] font-medium text-amber-900 shadow-lg ring-1 ring-amber-200"
        >
          {notice}
        </div>
      )}

      {open && !orgView && (
        <div
          role="menu"
          data-testid="impersonation-menu"
          className="pointer-events-auto w-[min(20rem,calc(100vw-2rem))] rounded-2xl bg-white p-1.5 text-start text-[13px] text-neutral-700 shadow-[0_12px_40px_rgba(0,0,0,0.18)] ring-1 ring-black/5"
        >
          <div className="px-2.5 pb-2 pt-1.5">
            <p className="truncate font-semibold text-neutral-900">{t('impersonation.viewing_as_name', { name })}</p>
            <p className="truncate text-[12px] text-neutral-500">
              {imp.org?.name}
              {roleLabel && !isPreview ? ` · ${roleLabel}` : ''}
            </p>
          </div>

          <div className="relative px-1">
            <MagnifyingGlass size={14} className="pointer-events-none absolute start-3.5 top-1/2 -translate-y-1/2 text-neutral-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('impersonation.switch_search')}
              aria-label={t('impersonation.switch_search')}
              className="h-8 w-full rounded-lg bg-neutral-100 ps-8 pe-2 text-[13px] text-neutral-900 placeholder:text-neutral-400 outline-none focus:ring-2 focus:ring-amber-400/60"
              data-testid="impersonation-search"
              autoFocus
            />
          </div>
          <div className="mt-1 max-h-48 overflow-y-auto">
            {members.slice(0, 8).map((m) => (
              <button
                key={m.user_id}
                type="button"
                role="menuitem"
                disabled={busy}
                onClick={() => void doSwitch({ user_id: m.user_id })}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-start outline-none hover:bg-neutral-100 focus-visible:bg-neutral-100 disabled:opacity-50"
                data-testid={`impersonation-switch-${m.username}`}
              >
                <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-neutral-200 text-[11px] font-semibold text-neutral-700">
                  {(m.name || m.username).slice(0, 1).toUpperCase()}
                </span>
                <span className="min-w-0 flex-1 truncate text-neutral-900">{m.name}</span>
                <span className="shrink-0 text-[11px] text-neutral-500">{m.role_label}</span>
              </button>
            ))}
            {targets && members.length === 0 && <p className="px-2.5 py-2 text-[12px] text-neutral-500">{t('impersonation.switch_no_members')}</p>}
          </div>

          <div className="mx-1 my-1 h-px bg-neutral-200" />
          <p className="px-2.5 pb-1 pt-1 text-[11px] font-semibold text-neutral-500">{t('impersonation.switch_role')}</p>
          <div className="flex flex-wrap gap-1 px-2 pb-1.5">
            {(targets?.roles ?? []).map((r) => {
              const current = isPreview && imp.target.role_id === r.id
              return (
                <button
                  key={r.id}
                  type="button"
                  role="menuitemradio"
                  aria-checked={current}
                  disabled={busy || current}
                  onClick={() => void doSwitch({ role_id: r.id })}
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[12px] font-medium outline-none focus-visible:ring-2 focus-visible:ring-amber-400 ${
                    current ? 'bg-amber-100 text-amber-900' : 'bg-neutral-100 text-neutral-700 hover:bg-neutral-200'
                  }`}
                  data-testid={`impersonation-role-${r.id}`}
                >
                  {current ? <Check size={11} weight="bold" /> : <UsersThree size={11} />}
                  {r.name}
                </button>
              )
            })}
          </div>

          <div className="mx-1 my-1 h-px bg-neutral-200" />
          {notice && (
            <p role="alert" className="mx-1 mb-1 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[12px] text-amber-900">
              {notice}
            </p>
          )}
          <Toggle
            on={readOnly}
            disabled={busy || isPreview || (readOnly && imp.can_full === false)}
            onClick={() => void doSwitch({ mode: readOnly ? 'full' : 'read_only' })}
            label={t('impersonation.read_only')}
            icon={<Eye size={15} />}
          />
          {!readOnly && (
            <Toggle
              on={imp.allow_messaging}
              disabled={busy}
              onClick={() => void doSwitch({ allow_messaging: !imp.allow_messaging })}
              label={t('impersonation.allow_messaging')}
              icon={<ChatCircleText size={15} />}
            />
          )}
          <div className="mx-1 my-1 h-px bg-neutral-200" />
          <button
            type="button"
            role="menuitem"
            onClick={() => void finish('ended')}
            disabled={busy}
            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-start text-[13px] font-semibold text-neutral-900 outline-none hover:bg-neutral-100 disabled:opacity-60"
          >
            <SignOut size={15} className="text-neutral-500" />
            {t('impersonation.end_long')}
          </button>
        </div>
      )}
    </div>
  )
}

// The tab's session was replaced: say by what, and let the person pick where
// to go. Covers the page, so nothing more runs as the old member here.
function MovedCard({ imp, moved }: { imp: ImpersonationSession; moved: ImpersonationMove }) {
  const { t } = useTranslation()
  const thisOrg = imp.org?.name || imp.org?.slug || ''
  const otherOrg = moved.orgName || moved.orgSlug || ''
  const sameOrg = !!moved.orgSlug && moved.orgSlug === imp.org?.slug
  const here = () => {
    const slug = imp.org?.slug
    if (!slug) return
    window.location.assign(enterUrl(slug, `${window.location.pathname}${window.location.search}`))
  }
  return (
    <div
      className="pointer-events-auto fixed inset-0 flex items-center justify-center p-4"
      style={{ background: 'rgba(10,10,12,0.55)' }}
      data-testid="impersonation-moved"
    >
      <div role="dialog" aria-modal="true" className="w-full max-w-sm rounded-2xl bg-white p-5 text-start text-neutral-700 shadow-[0_24px_60px_rgba(0,0,0,0.28)] ring-1 ring-black/5">
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-amber-100 text-amber-700">
            <UserSwitch size={18} weight="bold" />
          </span>
          <div className="min-w-0">
            <p className="font-semibold text-neutral-900">{t('impersonation.moved_title')}</p>
            <p className="mt-0.5 text-[13px] text-neutral-600">
              {otherOrg && !sameOrg
                ? t('impersonation.moved_desc', { org: otherOrg, name: moved.targetLabel || '', here: thisOrg })
                : t('impersonation.moved_desc_same', { here: thisOrg })}
            </p>
          </div>
        </div>
        <div className="mt-4 flex flex-col gap-1.5">
          {moved.orgSlug && !sameOrg && (
            <a
              href={orgHomeUrl(moved.orgSlug)}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-neutral-950 px-3 py-2 text-[13px] font-semibold text-white hover:bg-neutral-800"
              data-testid="impersonation-moved-open"
            >
              <ArrowSquareOut size={14} />
              {t('impersonation.moved_open', { org: otherOrg })}
            </a>
          )}
          {imp.org?.slug && imp.scope !== 'org' && (
            <button
              type="button"
              // Same org (another member, or a fresh session): just load it here.
              onClick={sameOrg ? () => window.location.reload() : here}
              className="rounded-xl bg-neutral-100 px-3 py-2 text-[13px] font-semibold text-neutral-900 hover:bg-neutral-200"
              data-testid="impersonation-moved-here"
            >
              {sameOrg ? t('impersonation.moved_reload') : t('impersonation.moved_here', { org: thisOrg })}
            </button>
          )}
          <a
            href={consoleUrl(null, readCookie('LH_frontend_domain'))}
            className="rounded-xl px-3 py-2 text-center text-[13px] font-semibold text-neutral-600 hover:text-neutral-900"
          >
            {t('impersonation.back_to_console')}
          </a>
        </div>
      </div>
    </div>
  )
}
