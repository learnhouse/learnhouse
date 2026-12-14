'use client'

/*
 Accessible mode (lib/a11y/preferences.ts) as React state.

 - What is painted lives on <html data-a11y-*>; a11y-init.js set it before the
   first paint, so this provider only mirrors it (useSyncExternalStore: the
   server and the hydration pass see the defaults, then the real value).
 - setPrefs paints, saves to this browser and, for a signed-in reader, saves
   to the account (PUT /users/me/preferences), so other browsers follow.
 - When the session arrives with an account setup that differs from this
   browser's, the account wins (once per account value, so a later change
   here is not undone by a session refetch).
 - Other tabs follow through the storage event.
 - Reduced motion also stops JS animations (the `motion` library), whether
   the reader asked here or in the OS.
 - Owns the quick settings dialog, so any button, menu, skip link or palette
   entry can open it with openSettings().
*/

import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import dynamic from 'next/dynamic'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { getAPIUrl } from '@services/config/config'
import { RequestBodyWithAuthHeader } from '@services/utils/ts/requests'
import {
  A11Y_CHANGE_EVENT,
  A11Y_STORAGE_KEY,
  DEFAULT_A11Y_PREFS,
  applyA11yPrefs,
  effectiveA11yPrefs,
  parseA11yPrefs,
  readA11yPrefs,
  readStoredA11yPrefs,
  sameA11yPrefs,
  storeA11yPrefs,
  withEnabled,
  type A11yPrefs,
} from '@/lib/a11y/preferences'

// The dialog and the reading guide are closed / off for almost everyone:
// their code loads only once they are needed.
const AccessibilityDialog = dynamic(() => import('@components/Objects/Accessibility/AccessibilityDialog'), { ssr: false })
const ReadingGuide = dynamic(() => import('@components/Objects/Accessibility/ReadingGuide'), { ssr: false })

type Ctx = {
  /** The stored setup (kept while the mode is off). */
  prefs: A11yPrefs
  /** What applies right now (the defaults while the mode is off). */
  active: A11yPrefs
  setPrefs: (_next: Partial<A11yPrefs>) => void
  setEnabled: (_enabled: boolean) => void
  toggleEnabled: () => void
  /** Back to the standard look and forget the setup. */
  reset: () => void
  settingsOpen: boolean
  openSettings: () => void
  setSettingsOpen: (_open: boolean) => void
}

const AccessibilityContext = createContext<Ctx>({
  prefs: DEFAULT_A11Y_PREFS,
  active: DEFAULT_A11Y_PREFS,
  setPrefs: () => {},
  setEnabled: () => {},
  toggleEnabled: () => {},
  reset: () => {},
  settingsOpen: false,
  openSettings: () => {},
  setSettingsOpen: () => {},
})

function subscribe(onChange: () => void) {
  window.addEventListener(A11Y_CHANGE_EVENT, onChange)
  return () => window.removeEventListener(A11Y_CHANGE_EVENT, onChange)
}

const serverSnapshot = () => DEFAULT_A11Y_PREFS

export async function saveAccountA11yPrefs(prefs: A11yPrefs, accessToken: string): Promise<boolean> {
  try {
    const res = await fetch(
      `${getAPIUrl()}users/me/preferences`,
      RequestBodyWithAuthHeader('PUT', { accessibility: prefs }, null, accessToken)
    )
    return res.ok
  } catch {
    return false
  }
}

/** JS animations (motion/react) follow reduced motion: the reader's choice here, or the OS. */
function useMotionFollowsPreference(reduce: boolean) {
  const [osReduce, setOsReduce] = useState(false)
  useEffect(() => {
    let mq: MediaQueryList
    try {
      mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    } catch {
      return
    }
    const update = () => setOsReduce(mq.matches)
    update()
    mq.addEventListener?.('change', update)
    return () => mq.removeEventListener?.('change', update)
  }, [])
  const skip = reduce || osReduce
  const touched = useRef(false)
  useEffect(() => {
    // Nothing to undo for someone who never asked: don't load motion for them.
    if (!skip && !touched.current) return
    touched.current = true
    let cancelled = false
    void import('motion/react')
      .then((m) => {
        if (!cancelled) m.MotionGlobalConfig.skipAnimations = skip
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [skip])
}

/**
 "No autoplay" for every <video> and <audio> on the page, whichever component
 drew it (lesson player, onboarding video, landing blocks, editor blocks,
 podcasts): a play that starts without a recent click, tap or key press is
 paused at once. Plays the reader starts (or that their click starts in code)
 carry the browser's user activation and go through.
*/
export function shouldBlockAutoplay(now: number, lastGesture: number, userActivationActive: boolean | undefined): boolean {
  if (userActivationActive) return false
  return now - lastGesture > 1500
}

function useStopAutoplay(active: boolean) {
  useEffect(() => {
    if (!active) return
    let lastGesture = 0
    const onGesture = () => {
      lastGesture = Date.now()
    }
    const onPlay = (e: Event) => {
      const media = e.target
      if (!(media instanceof HTMLMediaElement)) return
      const activation = (navigator as Navigator & { userActivation?: { isActive: boolean } }).userActivation
      if (shouldBlockAutoplay(Date.now(), lastGesture, activation?.isActive)) media.pause()
    }
    window.addEventListener('pointerdown', onGesture, true)
    window.addEventListener('keydown', onGesture, true)
    // `play` does not bubble: listen in the capture phase.
    document.addEventListener('play', onPlay, true)
    return () => {
      window.removeEventListener('pointerdown', onGesture, true)
      window.removeEventListener('keydown', onGesture, true)
      document.removeEventListener('play', onPlay, true)
    }
  }, [active])
}

export default function AccessibilityProvider({ children }: { children: React.ReactNode }) {
  const prefs = useSyncExternalStore(subscribe, readA11yPrefs, serverSnapshot)
  const session = useLHSession()
  const accessToken: string | undefined = session?.data?.tokens?.access_token
  const accountRaw: unknown = session?.data?.user?.ui_preferences?.accessibility
  const userId: unknown = session?.data?.user?.id
  const seen = useRef<string | null>(null)
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [settingsLoaded, setSettingsLoaded] = useState(false)

  // Account → this browser.
  useEffect(() => {
    if (session?.status !== 'authenticated' || !accountRaw || typeof accountRaw !== 'object') return
    const account = parseA11yPrefs(accountRaw)
    const key = `${String(userId)}:${JSON.stringify(account)}`
    if (seen.current === key) return
    seen.current = key
    if (!sameA11yPrefs(account, readStoredA11yPrefs()) || !sameA11yPrefs(account, readA11yPrefs())) {
      storeA11yPrefs(account)
      applyA11yPrefs(account)
    }
  }, [session?.status, accountRaw, userId])

  // Other tabs.
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key !== A11Y_STORAGE_KEY) return
      let next = DEFAULT_A11Y_PREFS
      try {
        next = e.newValue ? parseA11yPrefs(JSON.parse(e.newValue)) : DEFAULT_A11Y_PREFS
      } catch {
        next = DEFAULT_A11Y_PREFS
      }
      applyA11yPrefs({ ...next })
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  useEffect(() => () => {
    if (saveTimer.current) clearTimeout(saveTimer.current)
  }, [])

  const commit = useCallback(
    (next: A11yPrefs) => {
      storeA11yPrefs(next)
      applyA11yPrefs(next)
      if (session?.status === 'authenticated' && accessToken) {
        seen.current = `${String(userId)}:${JSON.stringify(next)}`
        // Steppers (text size) fire in bursts: save the last value once.
        if (saveTimer.current) clearTimeout(saveTimer.current)
        saveTimer.current = setTimeout(() => {
          void saveAccountA11yPrefs(next, accessToken)
        }, 500)
      }
    },
    [session?.status, accessToken, userId]
  )

  const setPrefs = useCallback(
    (patch: Partial<A11yPrefs>) => {
      const base = readA11yPrefs()
      // Changing any setting while the mode is off turns it on: the reader
      // clearly wants that adjustment to apply.
      const next = parseA11yPrefs({ ...base, ...patch, enabled: patch.enabled ?? true })
      commit(next)
    },
    [commit]
  )

  const setEnabled = useCallback((enabled: boolean) => commit(withEnabled(readA11yPrefs(), enabled)), [commit])
  const toggleEnabled = useCallback(() => setEnabled(!readA11yPrefs().enabled), [setEnabled])
  const reset = useCallback(() => commit({ ...DEFAULT_A11Y_PREFS }), [commit])
  const openSettings = useCallback(() => {
    setSettingsLoaded(true)
    setSettingsOpen(true)
  }, [])

  const active = useMemo(() => effectiveA11yPrefs(prefs), [prefs])
  useMotionFollowsPreference(active.reduceMotion)
  useStopAutoplay(active.stopAutoplay)

  const value = useMemo(
    () => ({ prefs, active, setPrefs, setEnabled, toggleEnabled, reset, settingsOpen, openSettings, setSettingsOpen }),
    [prefs, active, setPrefs, setEnabled, toggleEnabled, reset, settingsOpen, openSettings]
  )
  return (
    <AccessibilityContext.Provider value={value}>
      {children}
      {settingsLoaded && <AccessibilityDialog open={settingsOpen} onOpenChange={setSettingsOpen} />}
      {active.readingGuide && <ReadingGuide />}
    </AccessibilityContext.Provider>
  )
}

export function useAccessibility() {
  return useContext(AccessibilityContext)
}

/** Just the adjustments that apply right now (defaults while the mode is off). */
export function useA11yActive(): A11yPrefs {
  return useContext(AccessibilityContext).active
}
