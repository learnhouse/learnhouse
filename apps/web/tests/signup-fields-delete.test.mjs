import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

const source = readFileSync(
  new URL('../components/Dashboard/Pages/Users/OrgAccess/OrgSignupFields.tsx', import.meta.url),
  'utf8',
)
const requestRemove = source.match(/function requestRemove\([\s\S]*?\r?\n {2}}\r?\n/)?.[0] ?? ''

// A saved signup field asks for a second click before it goes, and that second
// click has to remove it, not switch the warning off again (#1436).
describe('custom signup fields', () => {
  test('the second bin click on a saved field removes it', () => {
    expect(requestRemove).not.toBe('')
    // new fields, or a saved field already waiting for confirmation, are removed
    expect(requestRemove).toMatch(
      /if \(!savedKeys\.has\(field\.key\) \|\| confirmDelete === field\.uid\) \{\s*removeField\(field\.uid\)/,
    )
    // the first click on a saved field asks for confirmation instead of toggling it
    expect(requestRemove).toMatch(/setConfirmDelete\(field\.uid\)/)
    expect(requestRemove).not.toMatch(/=== field\.uid \? null/)
  })
})
