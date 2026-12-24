import { useSyncExternalStore } from 'react'

// A small value kept in this browser and shared by every component that reads
// it, across tabs too. Storage can be missing or throw (private windows,
// blocked site data): the value then lasts as long as the page.

export interface LocalStore<T> {
  get: (_key: string) => T
  set: (_key: string, _value: T) => void
  subscribe: (_listener: () => void) => () => void
  empty: T
}

export function createLocalStore<T>(parse: (_raw: unknown) => T, empty: T): LocalStore<T> {
  const values = new Map<string, T>()
  const listeners = new Set<() => void>()
  const notify = () => listeners.forEach((l) => l())

  const read = (key: string): T => {
    try {
      const raw = window.localStorage.getItem(key)
      return raw ? parse(JSON.parse(raw)) : empty
    } catch {
      return empty
    }
  }
  const get = (key: string): T => {
    if (typeof window === 'undefined' || !key) return empty
    if (!values.has(key)) values.set(key, read(key))
    return values.get(key) as T
  }
  const onStorage = (e: StorageEvent) => {
    if (e.key !== null && !values.has(e.key)) return
    if (e.key === null) values.clear()
    else values.delete(e.key)
    notify()
  }

  return {
    get,
    empty,
    set: (key, value) => {
      if (!key) return
      values.set(key, value)
      try {
        window.localStorage.setItem(key, JSON.stringify(value))
      } catch {
        // Kept in memory only.
      }
      notify()
    },
    subscribe: (listener) => {
      if (listeners.size === 0) window.addEventListener('storage', onStorage)
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
        if (listeners.size === 0) window.removeEventListener('storage', onStorage)
      }
    },
  }
}

export function useLocalStore<T>(store: LocalStore<T>, key: string): T {
  return useSyncExternalStore(store.subscribe, () => store.get(key), () => store.empty)
}
