'use client'
import { getCourseMetadata } from '@services/courses/courses'
import React, { createContext, useContext, useEffect, useReducer, useMemo, useCallback, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { queryKeys } from '@/lib/query/keys'
import { mergeOutline } from '@/lib/courseOutline'
import { useLHSession } from '@components/Contexts/LHSessionContext'


// Debounce manager for coordinating saves across components
class DebounceManager {
  private debounces: Map<string, { timer: NodeJS.Timeout; fn: () => void }> = new Map()
  private listeners: Set<() => void> = new Set()

  register(key: string, fn: () => void, delay: number) {
    this.cancel(key)
    const timer = setTimeout(() => {
      this.debounces.delete(key)
      fn()
    }, delay)
    this.debounces.set(key, { timer, fn })
  }

  cancel(key: string) {
    const entry = this.debounces.get(key)
    if (entry) {
      clearTimeout(entry.timer)
      this.debounces.delete(key)
    }
  }

  // Run the pending function immediately instead of waiting for the timer.
  // Used on unmount so in-flight edits are not discarded when a parent tab
  // switches away before the debounce fires.
  flush(key: string) {
    const entry = this.debounces.get(key)
    if (entry) {
      clearTimeout(entry.timer)
      this.debounces.delete(key)
      entry.fn()
    }
  }

  cancelAll() {
    this.debounces.forEach(entry => clearTimeout(entry.timer))
    this.debounces.clear()
  }

  hasPending(): boolean {
    return this.debounces.size > 0
  }

  // Subscribe to debounce state changes
  subscribe(listener: () => void) {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }
}

// Global debounce manager instance
const debounceManager = new DebounceManager()

export const useDebounceManager = () => debounceManager

// Types for better type safety
export interface CourseState {
  courseStructure: any
  // The outline before the moves that wait for Save, or null without any.
  outlineBase?: any[] | null
  // Counts the edits, so a save only settles the ones it has sent. Both are
  // optional: a read-only provider has nothing to save.
  edits?: number
  pendingChanges: Partial<any> // Track pending changes separately
  unsyncedChanges: Partial<any> // Immediate changes not yet debounce-merged into courseStructure
  isSaved: boolean
  isLoading: boolean
  isSaving: boolean // New: track saving state
  saveError: string | null // New: track save errors
  withUnpublishedActivities: boolean
  lastSyncedAt: number | null // Timestamp of last server sync
}

export type CourseAction =
  | { type: 'setCourseStructure'; payload: any }
  // Chapters or activities put in another place, until Save.
  | { type: 'moveOutline'; payload: any[] }
  | { type: 'updateField'; payload: { field: string; value: any } } // New: granular field update
  // Server-confirmed change (publish toggle, rename already saved): update the
  // structure without marking anything unsaved.
  | { type: 'patchStructure'; payload: Partial<any> }
  // The same for chapters and activities. A function, so it changes the outline
  // as it is when the server answers, with what was dragged in the meantime.
  | { type: 'patchOutline'; payload: (_chapters: any[]) => any[] }
  // The server's chapters, while something here waits for Save.
  | { type: 'mergeOutline'; payload: any[] }
  | { type: 'mergePendingChanges'; payload: Partial<any> } // New: merge pending changes
  | { type: 'setUnsyncedChanges'; payload: Partial<any> } // Immediate changes buffer
  | { type: 'clearUnsyncedChanges' }
  // What was sent: an edit made after it still waits.
  | { type: 'setIsSaved'; payload?: { edits: number; chapters?: any[] } }
  | { type: 'setIsNotSaved' }
  | { type: 'setIsLoaded' }
  | { type: 'setSaving'; payload: boolean }
  | { type: 'setSaveError'; payload: string | null }
  | { type: 'commitChanges'; payload?: { edits: number } } // New: commit pending changes to courseStructure
  | { type: 'rollbackChanges' } // New: discard pending changes
  | { type: 'syncFromServer'; payload: { data: any; timestamp: number } } // New: sync from server

export const CourseContext = createContext<CourseState | null>(null)
export const CourseDispatchContext = createContext<React.Dispatch<CourseAction> | null>(null)

export function CourseProvider({
  children,
  courseuuid,
  withUnpublishedActivities = false,
  initialCourseStructure,
  // Shown instead of the children when the course is gone (404), for
  // example deleted in another tab while this editor was open.
  notFoundFallback,
  // Learner pages: the content language list (useContentLanguage), so the
  // structure (chapter/activity names) comes in the language being read.
  // Editors never pass it and keep the source texts.
  lang,
}: any) {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const access_token = session?.data?.tokens?.access_token
  const lastServerDataRef = useRef<any>(null)

  // Normalise the UUID: callers may pass either the clean form ("abc123") or
  // the prefixed form ("course_abc123") depending on whether they read it from
  // the URL param or from the API response object.  We always use the clean
  // form for query keys so that CourseProvider, useCourseMeta, and any
  // standalone useQuery share a single cache entry.
  const cleanUuid = courseuuid.replace('course_', '')

  // For unpublished-activities variant there is no dedicated queryKeys entry,
  // so we fall back to a raw key. The canonical (non-unpublished) variant uses
  // queryKeys.courses.meta so invalidations from save actions land correctly.
  const queryKey = withUnpublishedActivities
    ? ['course', cleanUuid, 'meta', 'withUnpublished']
    : queryKeys.courses.meta(cleanUuid, lang || undefined)

  const { data: courseStructureData, error } = useQuery({
    queryKey,
    queryFn: () => getCourseMetadata(
      cleanUuid,
      {},
      access_token,
      withUnpublishedActivities ? { withUnpublishedActivities: true } : { slim: true, lang: lang || undefined }
    ),
    enabled: session?.status !== 'loading',
    staleTime: 60_000,
    refetchOnWindowFocus: false,
    refetchOnReconnect: true,
    placeholderData: initialCourseStructure ?? undefined,
  })

  const effectiveData = courseStructureData

  const initialState: CourseState = useMemo(() => ({
    courseStructure: effectiveData || { course_uuid: courseuuid },
    outlineBase: null,
    edits: 0,
    pendingChanges: {},
    unsyncedChanges: {},
    isSaved: true,
    isLoading: !effectiveData,
    isSaving: false,
    saveError: null,
    withUnpublishedActivities: withUnpublishedActivities,
    lastSyncedAt: effectiveData ? Date.now() : null,
  }), [courseuuid, effectiveData, withUnpublishedActivities])

  const [state, dispatch] = useReducer(courseReducer, initialState)

  // Track server data changes
  useEffect(() => {
    if (courseStructureData && !state.isSaving) {
      // Skip expensive JSON comparison if reference hasn't changed
      if (lastServerDataRef.current === courseStructureData) return

      try {
        const serverDataStr = JSON.stringify(courseStructureData)
        const lastServerDataStr = JSON.stringify(lastServerDataRef.current)

        if (serverDataStr !== lastServerDataStr) {
          lastServerDataRef.current = courseStructureData

          // Only auto-sync from server if we don't have unsaved local changes (e.g. drag-drop reorder)
          if (state.isSaved) {
            dispatch({
              type: 'syncFromServer',
              payload: { data: courseStructureData, timestamp: Date.now() }
            })
          } else if (courseStructureData.chapters) {
            // Unsaved edits stay, and so does what was added or deleted meanwhile.
            dispatch({ type: 'mergeOutline', payload: courseStructureData.chapters })
          }
        }
      } catch (e) {
        console.error('Failed to compare course data:', e)
      }
    }
  }, [courseStructureData, state.isSaving, state.isSaved])

  // Initial load
  useEffect(() => {
    if (effectiveData && state.isLoading) {
      dispatch({ type: 'setCourseStructure', payload: effectiveData })
      dispatch({ type: 'setIsLoaded' })
      lastServerDataRef.current = effectiveData
    }
  }, [effectiveData, state.isLoading])

  // 403/404 are handled by parent pages with a proper access-denied/not-found UI;
  // rendering a red banner here on top of that just adds noise. For any other
  // error (network, 500) we show a subtle inline message.
  if (error) {
    const status = (error as any)?.status
    if (status === 404 && notFoundFallback) {
      return <>{notFoundFallback}</>
    }
    if (status === 403 || status === 404) {
      // Still render the provider so children can call useCourse() without throwing;
      // they'll see isLoading:false and courseStructure as the stub, and the parent
      // page handles the access-denied redirect via useCourseRights.
      return (
        <CourseContext.Provider value={state}>
          <CourseDispatchContext.Provider value={dispatch}>
            {children}
          </CourseDispatchContext.Provider>
        </CourseContext.Provider>
      )
    }
    return <div className="p-4 text-center text-gray-500 text-sm">{t('course.load_failed_refresh')}</div>
  }

  // Always render the provider; consumers use state.isLoading to show skeletons.
  // Returning null here would unmount children before the context is provided,
  // causing useCourse() to throw "must be used within a CourseProvider".
  return (
    <CourseContext.Provider value={state}>
      <CourseDispatchContext.Provider value={dispatch}>
        {children}
      </CourseDispatchContext.Provider>
    </CourseContext.Provider>
  )
}

export function useCourse() {
  const context = useContext(CourseContext)
  if (!context) {
    throw new Error('useCourse must be used within a CourseProvider')
  }
  return context
}

export function useCourseDispatch() {
  const context = useContext(CourseDispatchContext)
  if (!context) {
    throw new Error('useCourseDispatch must be used within a CourseProvider')
  }
  return context
}

// Custom hook for form components to sync changes safely
export function useCourseFieldSync(componentId: string) {
  const dispatch = useCourseDispatch()
  const course = useCourse()
  const debounce = useDebounceManager()

  const syncChanges = useCallback((changes: Partial<any>, immediate: boolean = false) => {
    // Immediately mark unsaved and store changes so Save works even before debounce fires
    dispatch({ type: 'setIsNotSaved' })
    dispatch({ type: 'setUnsyncedChanges', payload: changes })

    const doSync = () => {
      dispatch({ type: 'mergePendingChanges', payload: changes })
      dispatch({ type: 'clearUnsyncedChanges' })
    }

    if (immediate) {
      debounce.cancel(componentId)
      doSync()
    } else {
      debounce.register(componentId, doSync, 500)
    }
  }, [dispatch, componentId, debounce])

  const cancelPendingSync = useCallback(() => {
    debounce.cancel(componentId)
  }, [componentId, debounce])

  // Cleanup on unmount: flush (not cancel) so tab-switches don't drop edits
  // made during the 500ms debounce window. CourseProvider typically stays
  // mounted across tabs, so the dispatch still lands safely.
  useEffect(() => {
    return () => {
      debounce.flush(componentId)
    }
  }, [componentId, debounce])

  return {
    syncChanges,
    cancelPendingSync,
    courseStructure: course.courseStructure,
    pendingChanges: course.pendingChanges,
    unsyncedChanges: course.unsyncedChanges,
    isLoading: course.isLoading,
    isSaved: course.isSaved,
    isSaving: course.isSaving,
  }
}

function courseReducer(state: CourseState, action: CourseAction): CourseState {
  switch (action.type) {
    case 'setCourseStructure':
      return {
        ...state,
        courseStructure: action.payload,
        pendingChanges: {}, // Clear pending changes when structure is set
      }

    case 'moveOutline':
      return {
        ...state,
        courseStructure: { ...state.courseStructure, chapters: action.payload },
        outlineBase: state.outlineBase ?? state.courseStructure.chapters,
        isSaved: false,
        edits: (state.edits ?? 0) + 1,
      }

    case 'updateField':
      return {
        ...state,
        courseStructure: {
          ...state.courseStructure,
          [action.payload.field]: action.payload.value,
        },
        isSaved: false,
        edits: (state.edits ?? 0) + 1,
      }

    case 'patchStructure':
      return {
        ...state,
        courseStructure: { ...state.courseStructure, ...action.payload },
      }

    case 'patchOutline':
      return {
        ...state,
        courseStructure: {
          ...state.courseStructure,
          chapters: action.payload(state.courseStructure.chapters ?? []),
        },
      }

    case 'mergeOutline':
      return {
        ...state,
        courseStructure: {
          ...state.courseStructure,
          chapters: state.outlineBase
            ? mergeOutline(state.courseStructure.chapters ?? [], action.payload, state.outlineBase)
            : action.payload,
        },
        outlineBase: state.outlineBase && action.payload,
      }

    case 'mergePendingChanges': {
      // Merge new changes with existing pending changes and courseStructure
      const mergedStructure = {
        ...state.courseStructure,
        ...state.pendingChanges,
        ...action.payload,
      }
      return {
        ...state,
        courseStructure: mergedStructure,
        pendingChanges: {
          ...state.pendingChanges,
          ...action.payload,
        },
      }
    }

    case 'setUnsyncedChanges':
      return {
        ...state,
        unsyncedChanges: { ...state.unsyncedChanges, ...action.payload },
      }

    case 'clearUnsyncedChanges':
      return { ...state, unsyncedChanges: {} }

    case 'commitChanges':
      if (action.payload && action.payload.edits !== state.edits) return state
      // Commit pending changes to courseStructure
      return {
        ...state,
        courseStructure: {
          ...state.courseStructure,
          ...state.pendingChanges,
        },
        pendingChanges: {},
        unsyncedChanges: {},
        isSaved: true,
      }

    case 'rollbackChanges':
      // Discard pending changes, revert to last synced state
      return {
        ...state,
        pendingChanges: {},
        unsyncedChanges: {},
        isSaved: true,
      }

    case 'syncFromServer':
      // Sync from server, preserving pending changes if any
      if (Object.keys(state.pendingChanges).length > 0) {
        // Keep pending changes on top of server data
        return {
          ...state,
          courseStructure: {
            ...action.payload.data,
            ...state.pendingChanges,
          },
          lastSyncedAt: action.payload.timestamp,
        }
      }
      return {
        ...state,
        courseStructure: action.payload.data,
        lastSyncedAt: action.payload.timestamp,
      }

    case 'setIsSaved':
      if (action.payload && action.payload.edits !== state.edits) {
        // A move made since started from what is saved now.
        return { ...state, outlineBase: state.outlineBase && (action.payload.chapters ?? state.outlineBase) }
      }
      return { ...state, isSaved: true, pendingChanges: {}, unsyncedChanges: {}, outlineBase: null }

    case 'setIsNotSaved':
      return { ...state, isSaved: false, edits: (state.edits ?? 0) + 1 }

    case 'setIsLoaded':
      return { ...state, isLoading: false }

    case 'setSaving':
      return { ...state, isSaving: action.payload }

    case 'setSaveError':
      return { ...state, saveError: action.payload }

    default:
      throw new Error(`Unhandled action type: ${(action as any).type}`)
  }
}
