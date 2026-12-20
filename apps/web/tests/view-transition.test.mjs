import { expect, test } from 'bun:test'

import { startViewTransition } from '../lib/viewTransition.ts'

const aborted = () => new DOMException('Transition was aborted because of invalid state', 'InvalidStateError')

test('returns false without running the update when the browser has no view transitions', () => {
  let ran = false
  expect(startViewTransition(() => { ran = true }, {})).toBe(false)
  expect(ran).toBe(false)
})

test('an aborted transition is not an unhandled rejection', async () => {
  const unhandled = []
  const onUnhandled = (reason) => unhandled.push(reason)
  process.on('unhandledRejection', onUnhandled)
  try {
    let ran = false
    const doc = {
      startViewTransition(update) {
        update()
        return { ready: Promise.reject(aborted()), finished: Promise.resolve() }
      },
    }
    expect(startViewTransition(() => { ran = true }, doc)).toBe(true)
    expect(ran).toBe(true)
    await new Promise((resolve) => setTimeout(resolve, 10))
    expect(unhandled).toEqual([])
  } finally {
    process.off('unhandledRejection', onUnhandled)
  }
})

test('calls startViewTransition on the document it belongs to', () => {
  const doc = {
    startViewTransition(update) {
      expect(this).toBe(doc)
      update()
      return undefined
    },
  }
  expect(startViewTransition(() => {}, doc)).toBe(true)
})
