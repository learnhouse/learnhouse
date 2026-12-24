import { getAPIUrl } from '@services/config/config'
import i18n from '@/lib/i18n'
import {
  RequestBodyFormWithAuthHeader,
  RequestBodyWithAuthHeader,
  errorHandling,
  getResponseMetadata,
} from '@services/utils/ts/requests'

export async function createActivity(
  data: any,
  chapter_id: any,
  org_id: any,
  access_token: string
) {
  data.content = data.content || {}
  // remove chapter_id from data
  delete data.chapterId

  const result = await fetch(
    `${getAPIUrl()}activities/?coursechapter_id=${chapter_id}&org_id=${org_id}`,
    RequestBodyWithAuthHeader('POST', data, null, access_token)
  )
  const res = await errorHandling(result)
  return res
}

/**
 * Upload a hosted-video activity with real upload progress (XHR, since fetch can't
 * report upload progress). Resolves with the created activity JSON. Used by the
 * background-upload flow so the modal can close immediately.
 */
export function createVideoActivityWithProgress(
  file: File,
  data: any,
  chapter_id: any,
  access_token: string,
  onProgress: (_percent: number) => void
): Promise<any> {
  const formData = new FormData()
  formData.append('chapter_id', chapter_id)
  formData.append('name', data.name)
  formData.append('video_file', file)
  if (data.details) {
    formData.append(
      'details',
      JSON.stringify({
        startTime: data.details.startTime || 0,
        endTime: data.details.endTime || null,
        autoplay: data.details.autoplay || false,
        muted: data.details.muted || false,
      })
    )
  }
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${getAPIUrl()}activities/video`)
    xhr.withCredentials = true
    xhr.setRequestHeader('Authorization', `Bearer ${access_token}`)
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress((e.loaded / e.total) * 100)
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText))
        } catch {
          resolve({})
        }
      } else if (xhr.status === 413) {
        reject(new Error('The file is too large to upload.'))
      } else {
        let detail: string | undefined
        try {
          detail = JSON.parse(xhr.responseText)?.detail
        } catch {
          /* non-JSON error body */
        }
        reject(new Error(detail || `Upload failed (HTTP ${xhr.status})`))
      }
    }
    xhr.onerror = () => reject(new Error('Network error during upload'))
    xhr.onabort = () => reject(new Error('Upload cancelled'))
    xhr.send(formData)
  })
}

export async function createFileActivity(
  file: File,
  type: string,
  data: any,
  chapter_id: any,
  access_token: string
) {
  // Send file thumbnail as form data
  const formData = new FormData()
  formData.append('chapter_id', chapter_id)

  let endpoint = ''

  if (type === 'video') {
    formData.append('name', data.name)
    formData.append('video_file', file)
    // Add video details
    if (data.details) {
      formData.append('details', JSON.stringify({
        startTime: data.details.startTime || 0,
        endTime: data.details.endTime || null,
        autoplay: data.details.autoplay || false,
        muted: data.details.muted || false
      }))
    }
    endpoint = `${getAPIUrl()}activities/video`
  } else if (type === 'documentpdf') {
    formData.append('pdf_file', file)
    formData.append('name', data.name)
    endpoint = `${getAPIUrl()}activities/documentpdf`
  } else {
    // Handle other file types here
  }

  const result: any = await fetch(
    endpoint,
    RequestBodyFormWithAuthHeader('POST', formData, null, access_token)
  )
  if (!result.ok) {
    // A too-large body is rejected by the reverse proxy (nginx) with a 413
    // and an HTML error page (not JSON), so surface a clear error instead of
    // letting `result.json()` blow up with "Unexpected token '<'".
    if (result.status === 413) {
      throw new Error(i18n.t('dashboard.courses.structure.activity.toasts.file_too_large'))
    }
    const detail = await result.json().catch(() => null)
    throw new Error(detail?.detail || i18n.t('dashboard.courses.structure.activity.toasts.upload_failed_http', { status: result.status }))
  }
  const res = await result.json()
  return res
}

export async function createExternalVideoActivity(
  data: any,
  activity: any,
  chapter_id: any,
  access_token: string
) {
  // add coursechapter_id to data
  data.chapter_id = String(chapter_id)
  data.activity_id = activity.id
  
  // Add video details with null checking
  const defaultDetails = {
    startTime: 0,
    endTime: null,
    autoplay: false,
    muted: false
  }

  const videoDetails = data.details ? {
    startTime: data.details.startTime ?? defaultDetails.startTime,
    endTime: data.details.endTime ?? defaultDetails.endTime,
    autoplay: data.details.autoplay ?? defaultDetails.autoplay,
    muted: data.details.muted ?? defaultDetails.muted
  } : defaultDetails

  data.details = JSON.stringify(videoDetails)

  const result = await fetch(
    `${getAPIUrl()}activities/external_video`,
    RequestBodyWithAuthHeader('POST', data, null, access_token)
  )
  const res = await errorHandling(result)
  return res
}

export async function getActivity(
  activity_uuid: any,
  next: any,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}`,
    RequestBodyWithAuthHeader('GET', null, next, access_token)
  )
  const res = await result.json()
  return res
}

export async function getActivityByID(
  activity_id: any,
  next: any,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/id/${activity_id}`,
    RequestBodyWithAuthHeader('GET', null, next, access_token)
  )
  const res = await result.json()
  return res
}

export async function deleteActivity(activity_uuid: any, access_token: string) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}`,
    RequestBodyWithAuthHeader('DELETE', null, null, access_token)
  )
  try {
    return await errorHandling(result)
  } catch (error) {
    // A stale editor can still show an activity another editor already removed.
    if (
      error instanceof Error && 'status' in error && error.status === 404 &&
      error.message === 'Activity not found'
    ) {
      return
    }
    throw error
  }
}

/**
 * An activity id that can't name a real activity: empty, or a stringified
 * missing value ("null", "undefined") from a link built before data loaded.
 */
export function isMissingActivityId(activity_uuid: unknown): boolean {
  if (activity_uuid === null || activity_uuid === undefined) return true
  const id = String(activity_uuid).replace(/^activity_/, '').trim()
  return id === '' || id === 'null' || id === 'undefined'
}

export async function getActivityWithAuthHeader(
  activity_uuid: any,
  next: any,
  access_token: string | null | undefined,
  // Learner content language list (`fr,en`): localized name/content when published.
  lang?: string
) {
  // Don't ask the API for /activities/activity_null.
  if (isMissingActivityId(activity_uuid)) return null
  const result = await fetch(
    `${getAPIUrl()}activities/activity_${activity_uuid}${lang ? `?lang=${encodeURIComponent(lang)}` : ''}`,
    RequestBodyWithAuthHeader('GET', null, next, access_token || undefined)
  )
  const res = await result.json()
  return res
}

export async function updateActivity(
  data: any,
  activity_uuid: string,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}`,
    RequestBodyWithAuthHeader('PUT', data, null, access_token)
  )
  const res = await getResponseMetadata(result)
  return res
}

export async function getActivityUserGroups(
  activity_uuid: string,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}/usergroups`,
    RequestBodyWithAuthHeader('GET', null, null, access_token)
  )
  return result.json()
}

export async function addUserGroupToActivity(
  activity_uuid: string,
  usergroup_uuid: string,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}/usergroups/${usergroup_uuid}`,
    RequestBodyWithAuthHeader('POST', null, null, access_token)
  )
  return errorHandling(result)
}

export async function removeUserGroupFromActivity(
  activity_uuid: string,
  usergroup_uuid: string,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}/usergroups/${usergroup_uuid}`,
    RequestBodyWithAuthHeader('DELETE', null, null, access_token)
  )
  return errorHandling(result)
}

export async function updateHostedVideoActivity(
  activityUuid: string,
  videoDetails: { startTime: number; endTime: number | null; autoplay: boolean; muted: boolean },
  access_token: string,
  name?: string,
  videoFile?: File | null,
) {
  const formData = new FormData()
  if (name) formData.append('name', name)
  formData.append('start_time', String(videoDetails.startTime))
  if (videoDetails.endTime !== null) formData.append('end_time', String(videoDetails.endTime))
  formData.append('autoplay', String(videoDetails.autoplay))
  formData.append('muted', String(videoDetails.muted))
  if (videoFile) formData.append('video_file', videoFile)
  const result = await fetch(
    `${getAPIUrl()}activities/video/${activityUuid}`,
    RequestBodyFormWithAuthHeader('PUT', formData, null, access_token)
  )
  return getResponseMetadata(result)
}

/** Upload an image as a video activity's thumbnail (any kind of video). */
export async function setVideoThumbnail(activityUuid: string, file: File, access_token: string) {
  const formData = new FormData()
  formData.append('thumbnail', file)
  const result = await fetch(
    `${getAPIUrl()}activities/video/${activityUuid}/thumbnail`,
    RequestBodyFormWithAuthHeader('PUT', formData, null, access_token)
  )
  return getResponseMetadata(result)
}

/** Drop a video activity's thumbnail; players go back to their default image. */
export async function removeVideoThumbnail(activityUuid: string, access_token: string) {
  const result = await fetch(
    `${getAPIUrl()}activities/video/${activityUuid}/thumbnail`,
    RequestBodyWithAuthHeader('DELETE', null, null, access_token)
  )
  return getResponseMetadata(result)
}

export interface CaptionsConfigPayload {
  enabled: boolean
  source_language: string
  languages: { code: string; label?: string }[]
}

/** Enable/disable AI captions + choose target languages (queues generation). */
export async function updateVideoCaptions(
  activityUuid: string,
  config: CaptionsConfigPayload,
  access_token: string,
) {
  const result = await fetch(
    `${getAPIUrl()}activities/video/${activityUuid}/captions`,
    RequestBodyWithAuthHeader('POST', config, null, access_token)
  )
  return getResponseMetadata(result)
}

export interface VideoChapterPayload {
  start: number
  title: string
}

/** Generate chapters from the video's ready captions (runs in the background). */
export async function generateVideoChapters(activityUuid: string, access_token: string) {
  const result = await fetch(
    `${getAPIUrl()}activities/video/${activityUuid}/chapters`,
    RequestBodyWithAuthHeader('POST', {}, null, access_token)
  )
  return getResponseMetadata(result)
}

/** Replace the video's chapters with an edited list (empty clears them). */
export async function saveVideoChapters(
  activityUuid: string,
  items: VideoChapterPayload[],
  access_token: string,
) {
  const result = await fetch(
    `${getAPIUrl()}activities/video/${activityUuid}/chapters`,
    RequestBodyWithAuthHeader('PUT', { items }, null, access_token)
  )
  return getResponseMetadata(result)
}

export async function updateExternalVideoActivity(
  activityUuid: string,
  youtubeUrl: string,
  videoDetails: { startTime: number; endTime: number | null; autoplay: boolean; muted: boolean },
  access_token: string,
  name?: string,
  type?: string,
) {
  const result = await fetch(
    `${getAPIUrl()}activities/external_video/${activityUuid}`,
    RequestBodyWithAuthHeader(
      'PUT',
      {
        name,
        uri: youtubeUrl,
        ...(type ? { type } : {}),
        startTime: videoDetails.startTime,
        endTime: videoDetails.endTime,
        autoplay: videoDetails.autoplay,
        muted: videoDetails.muted,
      },
      null,
      access_token
    )
  )
  return getResponseMetadata(result)
}

export async function getUrlPreview(url: string) {
  const result = await fetch(
    `${getAPIUrl()}utils/link-preview?url=${encodeURIComponent(url)}`,
    RequestBodyWithAuthHeader('GET', null, null, undefined)
  )
  const res = await result.json()
  return res
}

// Versioning API functions

export async function getActivityVersions(
  activity_uuid: string,
  access_token: string,
  limit: number = 20,
  offset: number = 0
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}/versions?limit=${limit}&offset=${offset}`,
    RequestBodyWithAuthHeader('GET', null, null, access_token)
  )
  const res = await result.json()
  return res
}

export async function getActivityVersion(
  activity_uuid: string,
  version_number: number,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}/versions/${version_number}`,
    RequestBodyWithAuthHeader('GET', null, null, access_token)
  )
  const res = await result.json()
  return res
}

export async function getActivityState(
  activity_uuid: string,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}/state`,
    RequestBodyWithAuthHeader('GET', null, null, access_token)
  )
  const res = await result.json()
  return res
}

export async function restoreActivityVersion(
  activity_uuid: string,
  version_number: number,
  access_token: string
) {
  const result = await fetch(
    `${getAPIUrl()}activities/${activity_uuid}/versions/${version_number}/restore`,
    RequestBodyWithAuthHeader('POST', null, null, access_token)
  )
  const res = await getResponseMetadata(result)
  return res
}

export async function updateDocumentActivity(
  activityUuid: string,
  access_token: string,
  name?: string,
  pdfFile?: File | null,
) {
  const formData = new FormData()
  if (name) formData.append('name', name)
  if (pdfFile) formData.append('pdf_file', pdfFile)
  const result = await fetch(
    `${getAPIUrl()}activities/documentpdf/${activityUuid}`,
    RequestBodyFormWithAuthHeader('PUT', formData, null, access_token)
  )
  return getResponseMetadata(result)
}
