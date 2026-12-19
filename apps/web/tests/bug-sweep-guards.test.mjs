// Guards against requests built from ids that haven't loaded yet, and the
// feature gate used before fetching plan-gated data. All ids are synthetic.

import { afterEach, beforeEach, describe, expect, test } from 'bun:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { courseCardThumbnail } from '../components/Objects/Thumbnails/CourseCard.tsx'
import ThumbnailImage from '../components/Objects/Thumbnails/ThumbnailImage.tsx'

import {
  getActivityBlockMediaDirectory,
  getActivityMediaDirectory,
  getActivityVideoStreamUrl,
  getBlockPosterUrl,
  getCommunityThumbnailMediaDirectory,
  getCourseThumbnailMediaDirectory,
  getFolderThumbnailMediaDirectory,
  getOrgLogoMediaDirectory,
  getPathThumbnailMediaDirectory,
  getPodcastThumbnailMediaDirectory,
  getUserAvatarMediaDirectory,
  hasMediaIds,
} from '../services/media/media.ts'
import { isMissingActivityId } from '../services/courses/activities.ts'
import { isOrgFeatureEnabled } from '../lib/features/orgFeature.ts'

const realWindow = globalThis.window

beforeEach(() => {
  globalThis.window = {
    location: { hostname: 'school.platform.test', host: 'school.platform.test' },
    __RUNTIME_CONFIG__: {
      NEXT_PUBLIC_LEARNHOUSE_DOMAIN: 'platform.test',
      NEXT_PUBLIC_LEARNHOUSE_BACKEND_URL: 'https://api.platform.test/',
    },
  }
})

afterEach(() => {
  globalThis.window = realWindow
})

describe('media URL builders while ids are loading', () => {
  test('missing ids are detected before a URL is built', () => {
    for (const org of ['', '   ', undefined, null, 'undefined', 'null']) {
      expect(hasMediaIds(org, 'course_1')).toBe(false)
      expect(getCourseThumbnailMediaDirectory(org, 'course_1', 'thumb.png')).toBe('')
      expect(getPathThumbnailMediaDirectory(org, 'path_1', 'thumb.png')).toBe('')
      expect(getFolderThumbnailMediaDirectory(org, 'folder_1', 'thumb.png')).toBe('')
      expect(getPodcastThumbnailMediaDirectory(org, 'pod_1', 'thumb.png')).toBe('')
      expect(getCommunityThumbnailMediaDirectory(org, 'comm_1', 'thumb.png')).toBe('')
      expect(getOrgLogoMediaDirectory(org, 'logo.png')).toBe('')
      expect(getUserAvatarMediaDirectory(org, 'avatar.png')).toBe('')
      expect(getActivityVideoStreamUrl(org, 'course_1', 'activity_1', 'v.mp4')).toBe('')
      expect(getActivityBlockMediaDirectory(org, 'course_1', 'activity_1', 'block_1', 'i.png', 'imageBlock')).toBeUndefined()
      expect(getActivityMediaDirectory(org, 'course_1', 'activity_1', 'v.mp4', 'video')).toBeUndefined()
    }
    expect(hasMediaIds('org_1', '')).toBe(false)
    expect(getCourseThumbnailMediaDirectory('org_1', 'course_1', '')).toBe('')
    expect(hasMediaIds('org_1', 'course_1', 'activity_1')).toBe(true)
  })

  test('a course cover resolves only when all three values have loaded', () => {
    const course = { course_uuid: 'course_1', thumbnail_image: 'cover.jpg' }
    const renderCover = (org) => renderToStaticMarkup(
      createElement(ThumbnailImage, { src: courseCardThumbnail(org, course) }),
    )
    expect(renderCover(undefined)).toContain('src="/empty_thumbnail.png"')
    expect(renderCover(' undefined ')).not.toContain('/content/orgs/')
    expect(courseCardThumbnail('org_1', { ...course, course_uuid: undefined })).toBeNull()
    expect(courseCardThumbnail('org_1', { ...course, thumbnail_image: null })).toBeNull()
    expect(renderCover('org_1')).toContain(
      'src="https://api.platform.test/content/orgs/org_1/courses/course_1/thumbnails/cover.jpg"',
    )
  })

  test('hosted avatars keep their provider URL and uploads use the user directory', () => {
    const photo = 'https://lh3.googleusercontent.com/a-/photo=s96-c'
    expect(getUserAvatarMediaDirectory(undefined, photo)).toBe(photo)
    expect(getUserAvatarMediaDirectory('user_1', photo)).toBe(photo)
    expect(getUserAvatarMediaDirectory('user_1', 'portrait.jpg')).toBe(
      'https://api.platform.test/content/users/user_1/avatars/portrait.jpg',
    )
  })

  test('block posters need an extension and can refer to an earlier activity', () => {
    const poster = { block_uuid: 'b', content: { file_id: 'cover', activity_uuid: 'a' } }
    expect(getBlockPosterUrl(poster, 'o', 'c', undefined)).toBeNull()
    poster.content.file_format = 'png'
    expect(getBlockPosterUrl(poster, 'o', 'c', undefined)).toBe(
      'https://api.platform.test/content/orgs/o/courses/c/activities/a/dynamic/blocks/imageBlock/b/cover.png',
    )
  })

  test('builders keep their return values (the SDK compiles them in)', () => {
    expect(getCourseThumbnailMediaDirectory('org_1', 'course_1', 'thumb.png')).toBe(
      'https://api.platform.test/content/orgs/org_1/courses/course_1/thumbnails/thumb.png',
    )
    expect(getActivityBlockMediaDirectory('org_1', 'course_1', 'activity_1', 'block_1', 'i.png', 'imageBlock')).toContain(
      'content/orgs/org_1/courses/course_1/activities/activity_1/dynamic/blocks/imageBlock/block_1/i.png',
    )
  })
})

describe('activity ids', () => {
  test('stringified missing values are not activity ids', () => {
    for (const id of ['', 'null', 'undefined', 'activity_null', null, undefined, '  ']) {
      expect(isMissingActivityId(id)).toBe(true)
    }
    expect(isMissingActivityId('abc123')).toBe(false)
    expect(isMissingActivityId('activity_abc123')).toBe(false)
  })
})

describe('resolved feature gate', () => {
  test('only an explicitly enabled feature counts', () => {
    const org = (live) => ({ config: { config: { resolved_features: { live_sessions: live } } } })
    expect(isOrgFeatureEnabled(org({ enabled: true }), 'live_sessions')).toBe(true)
    expect(isOrgFeatureEnabled(org({ enabled: false }), 'live_sessions')).toBe(false)
    expect(isOrgFeatureEnabled(org(undefined), 'live_sessions')).toBe(false)
    expect(isOrgFeatureEnabled(null, 'live_sessions')).toBe(false)
  })
})
