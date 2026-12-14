import React from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { LearnHouseActivity, LearnHouseProvider } from '../dist/index.js'

// Library blocks in a lesson: plays and podcasts show inside it through their
// embed on the LearnHouse site; courses, communities and boards are cards that
// link there. Addresses need the site (siteUrl) and the org's slug.

const BASE = 'https://api.example.com'
const SITE = 'https://learn.example.com'
const ORG = 'org_test'

const doc = {
  type: 'doc',
  content: [
    { type: 'blockLibrary', attrs: { resourceUuid: 'playground_abc', resourceType: 'playground', snapshot: { name: 'Fractions lab' } } },
    { type: 'blockLibrary', attrs: { resourceUuid: 'podcast_7', resourceType: 'podcast', snapshot: { name: 'Money talk' } } },
    { type: 'blockLibrary', attrs: { resourceUuid: 'board_9', resourceType: 'board', snapshot: { name: 'Team board' } } },
    { type: 'blockLibrary', attrs: { resourceUuid: 'playground_def', resourceType: 'playground', snapshot: { name: 'Card play' }, display: 'card' } },
  ],
}

function mockFetch(routes: Record<string, unknown>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input instanceof Request ? input.url : input)
    const hit = Object.entries(routes).find(([path]) => url.includes(path))
    if (!hit) return new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 })
    return new Response(JSON.stringify(hit[1]), { status: 200, headers: { 'content-type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const orgRoute = { [`/orgs/uuid/${ORG}`]: { id: 1, org_uuid: ORG, slug: 'acme', name: 'Acme' } }
const orgCalls = (fetchMock: ReturnType<typeof mockFetch>) =>
  fetchMock.mock.calls.filter(([input]) => String(input instanceof Request ? input.url : input).includes('/orgs/uuid/')).length

const renderDoc = (providerProps: Record<string, any> = {}, content: any = doc) =>
  render(
    <LearnHouseProvider baseUrl={BASE} {...providerProps}>
      <LearnHouseActivity content={content} orgId={ORG} />
    </LearnHouseProvider>,
  )

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('Library blocks with a siteUrl', () => {
  it('frames plays and podcasts from the site and links the rest there', async () => {
    const fetchMock = mockFetch(orgRoute)
    const { container } = renderDoc({ siteUrl: `${SITE}/` })

    await waitFor(() => expect(container.querySelector('iframe[src$="/play/playground_abc"]')).toBeTruthy(), { timeout: 30000 })
    expect(container.querySelector('iframe[src$="/play/playground_abc"]')!.getAttribute('src')).toBe(`${SITE}/embed/acme/play/playground_abc`)
    expect(container.querySelector('iframe[src$="/podcast/7"]')!.getAttribute('src')).toBe(`${SITE}/embed/acme/podcast/7`)
    expect(container.querySelector('iframe[title="Fractions lab"]')).toBeTruthy()

    // A board is never framed outside the site: it is a card with a link.
    expect(container.querySelector('iframe[src*="/board/"]')).toBeNull()
    expect(screen.getByText('Team board')).toBeTruthy()
    expect(container.querySelector(`a[href="${SITE}/board/9"]`)).toBeTruthy()

    // The author chose a card for this play.
    expect(container.querySelector('iframe[src*="playground_def"]')).toBeNull()
    expect(screen.getByText('Card play')).toBeTruthy()
    expect(container.querySelector(`a[href="${SITE}/playground/playground_def"]`)).toBeTruthy()

    expect(orgCalls(fetchMock)).toBe(1)
  }, 60000)

  it('siteUrl on the activity works without the provider', async () => {
    mockFetch(orgRoute)
    // Clear the site the previous test configured.
    render(<LearnHouseProvider baseUrl={BASE}><span /></LearnHouseProvider>)
    cleanup()
    const { container } = render(<LearnHouseActivity baseUrl={BASE} siteUrl={SITE} content={doc} orgId={ORG} />)
    await waitFor(() => expect(container.querySelector(`iframe[src="${SITE}/embed/acme/play/playground_abc"]`)).toBeTruthy(), {
      timeout: 30000,
    })
  }, 60000)

  it('a document with no Library resource never looks the org up', async () => {
    const fetchMock = mockFetch(orgRoute)
    renderDoc({ siteUrl: SITE }, { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Plain lesson' }] }] })
    await screen.findByText('Plain lesson', {}, { timeout: 30000 })
    expect(orgCalls(fetchMock)).toBe(0)
  }, 60000)
})

describe('Library blocks without a siteUrl', () => {
  it('shows cards with no frame and no link, and never looks the org up', async () => {
    const fetchMock = mockFetch(orgRoute)
    const { container } = renderDoc()
    await screen.findByText('Fractions lab', {}, { timeout: 30000 })
    expect(screen.getByText('Team board')).toBeTruthy()
    expect(container.querySelector('iframe')).toBeNull()
    expect(container.querySelector('a[href*="/board/"], a[href*="/playground/"], a[href*="/embed/"]')).toBeNull()
    expect(orgCalls(fetchMock)).toBe(0)
  }, 60000)
})
