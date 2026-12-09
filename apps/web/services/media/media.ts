import { getBackendUrl, getConfig, isOnCustomDomain } from '@services/config/config'

function getMediaUrl() {
  const raw = getConfig('NEXT_PUBLIC_LEARNHOUSE_MEDIA_URL') || getBackendUrl();
  // Guarantee a trailing slash so callers can concatenate "content/..." without
  // producing "https://api.example.iocontent/..." when the base lacks a slash.
  return raw.endsWith('/') ? raw : `${raw}/`;
}

/**
 * True when every id a media path needs is present. While the org (or a
 * course/activity) is still loading its uuid is '' or undefined, and building
 * a URL anyway yields `content/orgs//courses/...`, which 404s. Callers check
 * this first and show their placeholder instead.
 */
export function hasMediaIds(...ids: unknown[]): boolean {
  return ids.every((id) =>
    typeof id === 'string' ? id !== '' && id !== 'undefined' && id !== 'null' : id != null
  )
}

function getApiUrl() {
  // On a custom domain the session cookie belongs to that host and is
  // SameSite=Lax, so a stream request sent straight to the backend arrives
  // without it and private media answers 401. Stay same-origin and go through
  // the /api/v1 proxy, like getAPIUrl() does for every other call.
  if (isOnCustomDomain()) return '/';
  // Normalize so URL building is correct whether or not the configured backend
  // URL carries a trailing slash (otherwise we'd get "...ioapi/v1/...").
  const base = getBackendUrl();
  return base.endsWith('/') ? base : `${base}/`;
}

/**
 * Get the streaming URL for an activity video.
 * Uses the optimized streaming endpoint with proper Range request support.
 */
export function getActivityVideoStreamUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  filename: string
) {
  return `${getApiUrl()}api/v1/stream/video/${orgUUID}/${courseUUID}/${activityUUID}/${filename}`
}

/**
 * Get the HLS master-playlist URL for an activity video.
 * The API returns the playlist (after an RBAC check) with segment URLs
 * presigned to R2, so hls.js streams segments directly from object storage.
 */
export function getActivityHlsMasterUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined
) {
  return `${getApiUrl()}api/v1/stream/hls/${orgUUID}/${courseUUID}/${activityUUID}/master.m3u8`
}

/**
 * Get the URL of an activity's HLS hover-preview sprite sheet. The API redirects
 * this to a presigned R2 URL; it's loaded as a CSS background image (no CORS).
 */
export function getActivityHlsThumbnailsUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  spritePath: string
) {
  return `${getApiUrl()}api/v1/stream/hls/${orgUUID}/${courseUUID}/${activityUUID}/${spritePath}`
}

/**
 * Get the URL of an activity's WebVTT caption track for a language. Served inline
 * by the API after an RBAC check (same access as the video).
 */
export function getActivityCaptionUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  lang: string
) {
  return `${getApiUrl()}api/v1/stream/captions/${orgUUID}/${courseUUID}/${activityUUID}/${lang}.vtt`
}

/**
 * Get the streaming URL for a video block.
 * Uses the optimized streaming endpoint with proper Range request support.
 */
export function getVideoBlockStreamUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  blockUUID: string | null | undefined,
  filename: string
) {
  return `${getApiUrl()}api/v1/stream/block/${orgUUID}/${courseUUID}/${activityUUID}/${blockUUID}/${filename}`
}

/**
 * HLS master-playlist URL for a video BLOCK (adaptive streaming). The API
 * presigns segment URLs to R2, the same pipeline as activity videos.
 */
export function getVideoBlockHlsMasterUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  blockUUID: string | null | undefined
) {
  return `${getApiUrl()}api/v1/stream/block-hls/${orgUUID}/${courseUUID}/${activityUUID}/${blockUUID}/master.m3u8`
}

/** URL of a video block's HLS hover-preview sprite sheet. */
export function getVideoBlockHlsThumbnailsUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  blockUUID: string | null | undefined,
  spritePath: string
) {
  return `${getApiUrl()}api/v1/stream/block-hls/${orgUUID}/${courseUUID}/${activityUUID}/${blockUUID}/${spritePath}`
}

/**
 * Get the streaming URL for an audio block.
 * Uses the optimized streaming endpoint with proper Range request support.
 */
export function getAudioBlockStreamUrl(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  blockUUID: string | null | undefined,
  filename: string
) {
  return `${getApiUrl()}api/v1/stream/block/audio/${orgUUID}/${courseUUID}/${activityUUID}/${blockUUID}/${filename}`
}

export function getCourseThumbnailMediaDirectory(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  fileId: string | null | undefined
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/thumbnails/${fileId}`
  return uri
}

/**
 * The image an author chose to stand for a video activity (its poster and
 * card). Public, like course thumbnails.
 */
export function getActivityThumbnailMediaDirectory(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  fileId: string | null | undefined
) {
  return `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/activities/${activityUUID}/thumbnails/${fileId}`
}

/**
 * Absolute URL for an AI-generated image (nano banana). Stored per-org under
 * content/orgs/{orgUUID}/ai_images/{fileId}, mirroring the other media helpers.
 */
export function getAIImageMediaDirectory(orgUUID: string, fileId: string) {
  return `${getMediaUrl()}content/orgs/${orgUUID}/ai_images/${fileId}`
}

export function getFolderThumbnailMediaDirectory(
  orgUUID: string,
  folderUUID: string,
  fileId: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/folders/${folderUUID}/thumbnails/${fileId}`
  return uri
}

export function getPathThumbnailMediaDirectory(
  orgUUID: string,
  pathUUID: string,
  fileId: string
) {
  return `${getMediaUrl()}content/orgs/${orgUUID}/paths/${pathUUID}/thumbnails/${fileId}`
}

export function getBoardThumbnailMediaDirectory(
  orgUUID: string,
  boardUUID: string,
  fileId: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/boards/${boardUUID}/thumbnails/${fileId}`
  return uri
}

export function getBoardMediaDirectory(
  orgUUID: string,
  boardUUID: string,
  fileId: string
) {
  return `${getMediaUrl()}content/orgs/${orgUUID}/boards/${boardUUID}/media/${fileId}`
}

export function getPlaygroundThumbnailMediaDirectory(
  orgUUID: string,
  playgroundUUID: string,
  fileId: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/playgrounds/${playgroundUUID}/thumbnails/${fileId}`
  return uri
}

export function getCommunityThumbnailMediaDirectory(
  orgUUID: string,
  communityUUID: string,
  fileId: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/communities/${communityUUID}/thumbnails/${fileId}`
  return uri
}

export function getOrgLandingMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/landing/${fileId}`
  return uri
}

export function getUserAvatarMediaDirectory(userUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/users/${userUUID}/avatars/${fileId}`
  return uri
}

/**
 * A video or video-embed block's poster: an uploaded image block stored on
 * the node. Null until it has a file and the ids to build its URL.
 */
export function getBlockPosterUrl(
  poster: { block_uuid?: string; content?: { file_id?: string; file_format?: string; activity_uuid?: string } } | null | undefined,
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined
): string | null {
  const content = poster?.content
  const activity = content?.activity_uuid || activityUUID
  if (!poster?.block_uuid || !content?.file_id || !orgUUID || !courseUUID || !activity) return null
  return `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/activities/${activity}/dynamic/blocks/imageBlock/${poster.block_uuid}/${content.file_id}.${content.file_format}`
}

export function getActivityBlockMediaDirectory(
  orgUUID: string | null | undefined,
  courseId: string | null | undefined,
  activityId: string | null | undefined,
  blockId: any,
  fileId: any,
  type: string
) {
  if (type == 'pdfBlock') {
    let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseId}/activities/${activityId}/dynamic/blocks/pdfBlock/${blockId}/${fileId}`
    return uri
  }
  if (type == 'videoBlock') {
    let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseId}/activities/${activityId}/dynamic/blocks/videoBlock/${blockId}/${fileId}`
    return uri
  }
  if (type == 'imageBlock') {
    let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseId}/activities/${activityId}/dynamic/blocks/imageBlock/${blockId}/${fileId}`
    return uri
  }
  if (type == 'audioBlock') {
    let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseId}/activities/${activityId}/dynamic/blocks/audioBlock/${blockId}/${fileId}`
    return uri
  }
}

export function getTaskRefFileDir(
  orgUUID: string,
  courseUUID: string,
  activityUUID: string,
  assignmentUUID: string,
  assignmentTaskUUID: string,
  fileID : string

) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/activities/${activityUUID}/assignments/${assignmentUUID}/tasks/${assignmentTaskUUID}/${fileID}`
  return uri
}

// The assignment-level model answer ("corrigé") document. Mirrors the task
// reference-file layout but hangs off the assignment, matching
// `upload_solution_file` on the API side.
export function getAssignmentSolutionFileDir(
  orgUUID: string,
  courseUUID: string,
  activityUUID: string,
  assignmentUUID: string,
  fileID: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/activities/${activityUUID}/assignments/${assignmentUUID}/solution/${fileID}`
  return uri
}

export function getTaskFileSubmissionDir(
  orgUUID: string,
  courseUUID: string,
  activityUUID: string,
  assignmentUUID: string,
  assignmentTaskUUID: string,
  fileSubID : string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/activities/${activityUUID}/assignments/${assignmentUUID}/tasks/${assignmentTaskUUID}/subs/${fileSubID}`
  return uri
}

export function getActivityMediaDirectory(
  orgUUID: string | null | undefined,
  courseUUID: string | null | undefined,
  activityUUID: string | null | undefined,
  fileId: string,
  activityType: string
) {
  if (activityType == 'video') {
    let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/activities/${activityUUID}/video/${fileId}`
    return uri
  }
  if (activityType == 'documentpdf') {
    let uri = `${getMediaUrl()}content/orgs/${orgUUID}/courses/${courseUUID}/activities/${activityUUID}/documentpdf/${fileId}`
    return uri
  }
}

export function getOrgLogoMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/logos/${fileId}`
  return uri
}

export function getOrgThumbnailMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/thumbnails/${fileId}`
  return uri
}

export function getOrgPreviewMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/previews/${fileId}`
  return uri
}

export function getOrgOgImageMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/og_images/${fileId}`
  return uri
}

export function getOrgAuthBackgroundMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/auth_backgrounds/${fileId}`
  return uri
}

export function getOrgSquareLogoMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/square_logos/${fileId}`
  return uri
}

export function getOrgFaviconMediaDirectory(orgUUID: string, fileId: string) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/favicons/${fileId}`
  return uri
}

/**
 * Get the URL for SCORM content files
 * Routes through a local proxy to ensure same-origin for SCORM API injection
 */
export function getScormContentUrl(
  orgUUID: string,
  courseUUID: string,
  activityUUID: string,
  filePath: string
) {
  // Use local proxy route to serve SCORM content from same origin
  // This is required for the SCORM API to work properly in iframes
  return `/api/scorm/${activityUUID}/content/${filePath}`
}

/**
 * Get the thumbnail URL for a podcast
 */
export function getPodcastThumbnailMediaDirectory(
  orgUUID: string,
  podcastUUID: string,
  fileId: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/podcasts/${podcastUUID}/thumbnails/${fileId}`
  return uri
}

/**
 * Get the thumbnail URL for a podcast episode
 */
export function getEpisodeThumbnailMediaDirectory(
  orgUUID: string,
  podcastUUID: string,
  episodeUUID: string,
  fileId: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/podcasts/${podcastUUID}/episodes/${episodeUUID}/thumbnails/${fileId}`
  return uri
}

/**
 * Get the direct media URL for a podcast episode audio file.
 */
export function getEpisodeAudioMediaDirectory(
  orgUUID: string,
  podcastUUID: string,
  episodeUUID: string,
  fileId: string
) {
  let uri = `${getMediaUrl()}content/orgs/${orgUUID}/podcasts/${podcastUUID}/episodes/${episodeUUID}/audio/${fileId}`
  return uri
}

/**
 * Get the streaming URL for a podcast episode audio file.
 * Uses the optimized streaming endpoint with proper Range request support.
 */
export function getPodcastAudioStreamUrl(
  orgUUID: string,
  podcastUUID: string,
  episodeUUID: string,
  filename: string
) {
  return `${getApiUrl()}api/v1/stream/audio/${orgUUID}/${podcastUUID}/${episodeUUID}/${filename}`
}

export function getLiveRecordingMediaUrl(contentPath: string) {
  return `${getMediaUrl()}content/${contentPath}`
}
