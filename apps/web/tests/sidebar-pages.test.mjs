import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'
import { SIDEBAR_SECTIONS, isSoloPlan, sectionOf } from '../lib/dash/sidebarPages.ts'

const optionalFeatures = readFileSync(new URL('../services/features/optionalFeatures.ts', import.meta.url), 'utf8')

describe('dashboard sidebar sections', () => {
  it('lists each page once', () => {
    const keys = Object.values(SIDEBAR_SECTIONS).flat()
    assert.equal(new Set(keys).size, keys.length)
  })

  it('offers a feature that is off in the section its page would join', () => {
    assert.equal(sectionOf('folders'), 'create')
    assert.equal(sectionOf('podcasts'), 'create')
    assert.equal(sectionOf('communities'), 'people')
    assert.equal(sectionOf('payments'), 'grow')
  })

  it('has a page for every optional feature', () => {
    const features = [...optionalFeatures.matchAll(/\bkey: '(\w+)'/g)].map((m) => m[1])
    assert.ok(features.length > 0)
    const pages = [...Object.values(SIDEBAR_SECTIONS).flat(), 'folders']
    assert.deepEqual(features.filter((f) => !pages.includes(f)), [])
  })

  it('treats the free and personal plans as one person', () => {
    assert.deepEqual(['free', 'personal', 'personal-family', 'standard', 'pro', 'business', 'enterprise', 'oss'].filter(isSoloPlan), ['free', 'personal', 'personal-family'])
  })
})
