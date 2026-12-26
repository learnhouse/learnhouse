import React from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { LearnHouseActivity, LearnHouseProvider } from '../dist/index.js'

// Blocks this renderer has no component for (Library resources, interactive
// exercises) are left out; the rest of the lesson reads as usual.

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const text = (value: string) => ({ type: 'paragraph', content: [{ type: 'text', text: value }] })

it('a lesson with blocks it cannot draw still shows everything else', async () => {
  const fetchMock = vi.fn(async () => new Response('{}', { status: 404 }))
  vi.stubGlobal('fetch', fetchMock)
  const onError = vi.fn()
  const content: any = {
    type: 'doc',
    content: [
      text('Before'),
      { type: 'blockLibrary', attrs: { resourceUuid: 'playground_abc', resourceType: 'playground', snapshot: { name: 'Fractions lab' } } },
      { type: 'expGaps', attrs: { title: 'Fill the gaps', text: 'Water boils at [[100]] degrees.' } },
      text('After'),
    ],
  }
  const { container } = render(
    <LearnHouseProvider baseUrl="https://api.example.com" siteUrl="https://learn.example.com">
      <LearnHouseActivity content={content} orgId="org_test" onError={onError} />
    </LearnHouseProvider>,
  )
  await screen.findByText('Before', {}, { timeout: 30000 })
  expect(screen.getByText('After')).toBeTruthy()
  expect(container.textContent).not.toContain('100')
  expect(container.querySelector('iframe')).toBeNull()
  expect(onError).not.toHaveBeenCalled()
  expect(fetchMock).not.toHaveBeenCalled()
}, 60000)
