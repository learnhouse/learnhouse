import { describe, expect, it } from 'vitest'
import { activityEmbedUrl, resourceEmbedUrl } from '../src'

describe('resourceEmbedUrl', () => {
  it('builds the play embed with the full playground uuid', () => {
    expect(resourceEmbedUrl({ siteUrl: 'https://learn.acme.com/', orgSlug: 'acme', kind: 'play', uuid: 'playground_abc' })).toBe(
      'https://learn.acme.com/embed/acme/play/playground_abc',
    )
  })

  it('takes a podcast with or without its prefix', () => {
    const a = resourceEmbedUrl({ siteUrl: 'https://learn.acme.com', orgSlug: 'acme', kind: 'podcast', uuid: 'podcast_xyz' })
    const b = resourceEmbedUrl({ siteUrl: 'https://learn.acme.com', orgSlug: 'acme', kind: 'podcast', uuid: 'xyz' })
    expect(a).toBe('https://learn.acme.com/embed/acme/podcast/xyz')
    expect(b).toBe(a)
  })

  it('keeps a site served under a path and escapes the parts', () => {
    expect(resourceEmbedUrl({ siteUrl: 'https://acme.com/learn//', orgSlug: 'a/b', kind: 'play', uuid: 'p?x' })).toBe(
      'https://acme.com/learn/embed/a%2Fb/play/p%3Fx',
    )
  })

  it('refuses a site that is not http(s)', () => {
    expect(() => resourceEmbedUrl({ siteUrl: 'javascript:alert(1)', orgSlug: 'acme', kind: 'play', uuid: 'p' })).toThrow(/http/)
    expect(() => resourceEmbedUrl({ siteUrl: 'not a url', orgSlug: 'acme', kind: 'play', uuid: 'p' })).toThrow()
  })
})

describe('activityEmbedUrl', () => {
  it('drops the course_ and activity_ prefixes', () => {
    expect(
      activityEmbedUrl({ siteUrl: 'https://learn.acme.com', orgSlug: 'acme', courseUuid: 'course_1', activityUuid: 'activity_2' }),
    ).toBe('https://learn.acme.com/embed/acme/course/1/activity/2')
  })
})
