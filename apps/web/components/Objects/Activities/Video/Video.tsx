import React from 'react'
import { preconnect } from 'react-dom'
import { useRouter } from 'next/navigation'
import { useTranslation } from 'react-i18next'
import { useOrg } from '@components/Contexts/OrgContext'
import { getUriWithOrg } from '@services/config/config'
import { getCourseThumbnailMediaDirectory } from '@services/media/media'
import LearnHousePlayer, { type PlayerNavItem } from './LearnHousePlayer'
import YouTubeFacade from './YouTubeFacade'
import VideoChapters from './VideoChapters'

// Vimeo, Loom and the registered providers (e.g. Enterprise players): their own
// chunk, fetched only when an activity uses one of them.
const ExternalVideoPlayer = React.lazy(() => import('./ExternalVideoPlayer'))
// The transcript reads the caption tracks; only videos that have them load it.
const VideoTranscript = React.lazy(() => import('./VideoTranscript'))
import { positiveIntParam } from '@/lib/copilot/sources'
import { useVideoProgress } from '@services/analytics/useVideoProgress'
import { registerVideoClock } from '@/lib/notes/videoClock'
import {
  clearSavedPosition,
  readPlaybackRate,
  readSavedPosition,
  resumePosition,
  savePlaybackRate,
  savePosition,
  throttle,
} from '@/lib/video/resume'
import ResumeChip from './ResumeChip'
import type { VideoPlayerControls } from './providers/types'
import {
  isActivityHlsReady,
  resolveActivityVideoSource,
  resolveHlsThumbnails,
  resolveActivityCaptions,
  resolveActivityChapters,
  resolveActivityThumbnail,
  resolveAdjacentActivities,
  spriteFrameStyle,
  urlOrigin,
} from './videoSource'

interface VideoDetails {
  startTime?: number
  endTime?: number | null
  autoplay?: boolean
  muted?: boolean
}

interface NeighborActivity {
  activity_uuid?: string
  name?: string
  published?: boolean
  activity_type?: string
  activity_sub_type?: string
  content?: { uri?: string; type?: string } | null
  extra_metadata?: VideoActivityProps['activity']['extra_metadata']
}

interface VideoActivityProps {
  activity: {
    name?: string
    activity_sub_type: string
    activity_uuid: string
    content: {
      filename?: string
      uri?: string
      /** External videos: youtube | vimeo | loom (absent = youtube). */
      type?: string
    }
    details?: VideoDetails
    extra_metadata?: {
      hls?: {
        status?: string
        thumbnails?: {
          url?: string
          interval?: number
          width?: number
          height?: number
          columns?: number
          rows?: number
        } | null
      }
      captions?: {
        enabled?: boolean
        languages?: { code?: string; label?: string; status?: string }[]
      } | null
      chapters?: { status?: string; items?: { start?: unknown; title?: unknown }[] } | null
      /** The image the author chose to stand for the video. */
      thumbnail?: { filename?: string } | null
    } | null
  }
  course: {
    course_uuid: string
    name?: string
    thumbnail_image?: string
    chapters?: { activities?: NeighborActivity[] }[]
  }
  orgUuid?: string
}

function VideoActivity({ activity, course, orgUuid }: VideoActivityProps) {
  const org = useOrg() as any
  const router = useRouter()
  const { t } = useTranslation()
  const [videoEl, setVideoEl] = React.useState<HTMLVideoElement | null>(null)
  const chapters = React.useMemo(() => resolveActivityChapters(activity), [activity])
  const resolvedOrgUuid = orgUuid || org?.org_uuid
  const [videoId, setVideoId] = React.useState('')
  // `?t=<seconds>` opens the video at a moment, e.g. from a copilot citation.
  // The player reads its start time when it initializes on the client; no
  // markup depends on it, so reading the URL during render is hydration-safe.
  const linkedStart = typeof window !== 'undefined' ? positiveIntParam(window.location.search, 't') : null
  const details = linkedStart ? { ...activity.details, startTime: linkedStart } : activity.details

  // Org analytics: video_progress at 25/50/75/100%.
  const { report: reportProgress, complete: completeProgress } = useVideoProgress(
    course?.course_uuid,
    activity?.activity_uuid,
  )
  React.useEffect(() => {
    if (!videoEl) return
    const onTimeUpdate = () => reportProgress(videoEl.currentTime, videoEl.duration)
    videoEl.addEventListener('timeupdate', onTimeUpdate)
    videoEl.addEventListener('ended', completeProgress)
    return () => {
      videoEl.removeEventListener('timeupdate', onTimeUpdate)
      videoEl.removeEventListener('ended', completeProgress)
    }
  }, [videoEl, reportProgress, completeProgress])

  // Resume: where this learner stopped last time (in this browser). A `?t=`
  // link opens at its own moment instead.
  const resumeKey = linkedStart ? undefined : activity?.activity_uuid
  // YouTube reports its resume once its player is ready.
  const [resumedAt, setResumedAt] = React.useState<number | null>(null)
  const [startedOver, setStartedOver] = React.useState(false)
  const saveResume = React.useMemo(
    () => throttle((time: number, duration: number) => savePosition(resumeKey, time, duration, activity.details?.endTime), 4000),
    [resumeKey, activity.details?.endTime],
  )
  const externalControls = React.useRef<VideoPlayerControls | null>(null)
  const startOver = () => {
    clearSavedPosition(resumeKey)
    setResumedAt(null)
    setStartedOver(true)
    externalControls.current?.seek(activity.details?.startTime || 0)
  }

  // The YouTube iframe has no timeupdate event: sample its position while it
  // plays.
  const youtubePoll = React.useRef<ReturnType<typeof setInterval> | null>(null)
  const stopYoutubePoll = React.useCallback(() => {
    if (youtubePoll.current) clearInterval(youtubePoll.current)
    youtubePoll.current = null
  }, [])
  React.useEffect(() => stopYoutubePoll, [stopYoutubePoll])
  const youtubeClockOff = React.useRef<(() => void) | null>(null)
  React.useEffect(() => () => youtubeClockOff.current?.(), [])
  const onYoutubeStateChange = (event: { data: number; target: any }) => {
    stopYoutubePoll()
    if (event.data === 0) {
      completeProgress()
      clearSavedPosition(resumeKey)
      return
    }
    if (event.data !== 1) return
    const player = event.target
    const sample = () => {
      Promise.all([player?.getCurrentTime?.(), player?.getDuration?.()])
        .then(([time, duration]) => {
          reportProgress(Number(time), Number(duration))
          saveResume(Number(time), Number(duration))
        })
        .catch(() => {})
    }
    sample()
    youtubePoll.current = setInterval(sample, 2000)
  }

  // External videos: which service plays it. Older activities have no type
  // and were always YouTube.
  const externalType = activity?.content?.type || 'youtube'
  const isYouTube = externalType === 'youtube'

  React.useEffect(() => {
    if (activity?.content?.uri && isYouTube) {
      var getYouTubeID = require('get-youtube-id')
      setVideoId(getYouTubeID(activity.content.uri))
    }
  }, [activity, org, isYouTube])

  // Timestamped notes read and seek non-YouTube external players too.
  const externalClockOff = React.useRef<(() => void) | null>(null)
  React.useEffect(() => () => externalClockOff.current?.(), [])
  const onExternalReady = (controls: VideoPlayerControls) => {
    externalControls.current = controls
    externalClockOff.current?.()
    externalClockOff.current = registerVideoClock({ getTime: controls.getTime, seek: controls.seek })
  }
  // Read once per activity: the saved spot to continue from, if any.
  const externalResume = React.useMemo(
    () =>
      resumePosition(readSavedPosition(resumeKey), {
        startTime: activity.details?.startTime,
        endTime: activity.details?.endTime,
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [resumeKey],
  )
  const externalChip = startedOver ? null : externalResume

  // Prefer adaptive HLS once transcoding is ready; otherwise fall back to the
  // (optimized) progressive MP4 so playback always works.
  const hlsReady = isActivityHlsReady(activity)

  // Previous / next activities for the paused screen. A video neighbour shows
  // its author's thumbnail, else a frame from its storyboard; anything else
  // falls back to the course thumbnail.
  const { prevItem, nextItem } = React.useMemo(() => {
    const cleanCourse = course?.course_uuid?.replace('course_', '')
    const base = getUriWithOrg(org?.slug, '') + `/course/${cleanCourse}/activity/`
    const courseThumb = course?.thumbnail_image
      ? getCourseThumbnailMediaDirectory(resolvedOrgUuid, course.course_uuid, course.thumbnail_image)
      : null
    const toItem = (a: NeighborActivity, label: string): PlayerNavItem => {
      const ids = { orgUuid: resolvedOrgUuid, courseUuid: course?.course_uuid, activityUuid: a.activity_uuid || '' }
      const own = resolveActivityThumbnail(a, ids)
      const sprite = !own && isActivityHlsReady(a) ? resolveHlsThumbnails(a, ids) : null
      return {
        label,
        title: a.name || '',
        previewStyle: sprite ? spriteFrameStyle(sprite) : null,
        imageUrl: own || courseThumb,
        onSelect: () => router.push(base + (a.activity_uuid || '').replace('activity_', '')),
      }
    }
    const { prev, next } = resolveAdjacentActivities(course, activity.activity_uuid)
    return {
      prevItem: prev ? toItem(prev, t('common.previous')) : null,
      nextItem: next
        ? toItem(next, t('common.next'))
        : {
            label: t('course.finish_course', 'Finish course'),
            title: course?.name || '',
            imageUrl: courseThumb,
            onSelect: () => router.push(base + 'end'),
          },
    }
  }, [course, activity.activity_uuid, org?.slug, resolvedOrgUuid, router, t])

  const getVideoSource = () =>
    resolveActivityVideoSource({
      hlsReady,
      orgUuid: resolvedOrgUuid,
      courseUuid: course?.course_uuid,
      activityUuid: activity.activity_uuid,
      filename: activity.content?.filename,
    })

  // Ready caption tracks of a hosted video (the transcript reads them too).
  const hostedCaptions =
    activity.activity_sub_type === 'SUBTYPE_VIDEO_HOSTED'
      ? resolveActivityCaptions(activity, {
          orgUuid: resolvedOrgUuid,
          courseUuid: course?.course_uuid,
          activityUuid: activity.activity_uuid,
        })
      : []

  // The author's thumbnail: the poster of every kind of video.
  const thumbnailUrl = resolveActivityThumbnail(activity, {
    orgUuid: resolvedOrgUuid,
    courseUuid: course?.course_uuid,
    activityUuid: activity.activity_uuid,
  })

  // Course thumbnail: the poster backdrop for an MP4 with no storyboard yet.
  const courseThumb = course?.thumbnail_image
    ? getCourseThumbnailMediaDirectory(resolvedOrgUuid, course.course_uuid, course.thumbnail_image)
    : null

  // Open the connection to the media origin while the player mounts, so the
  // first byte range (or playlist) doesn't pay for DNS + TLS on play.
  const mediaOrigin = activity.activity_sub_type === 'SUBTYPE_VIDEO_HOSTED' ? urlOrigin(getVideoSource().src) : null
  if (mediaOrigin) preconnect(mediaOrigin, { crossOrigin: 'use-credentials' })

  return (
    <div className="w-full max-w-full">
      {activity && (
        <>
          {activity.activity_sub_type === 'SUBTYPE_VIDEO_HOSTED' && (
            // lh-video-bleed: square corners on phones, where the page runs the
            // video edge to edge (player.css).
            <div className="w-full lh-video-bleed">
              <div className="lh-video-frame relative w-full aspect-video">
                {(() => {
                  const { src, isHls } = getVideoSource()
                  const thumbnails = isHls
                    ? resolveHlsThumbnails(activity, {
                        orgUuid: resolvedOrgUuid,
                        courseUuid: course?.course_uuid,
                        activityUuid: activity.activity_uuid,
                      })
                    : null
                  // Always compute the progressive MP4 URL so the player can fall
                  // back to it if the HLS source errors (partial/broken transcode).
                  const fallbackSrc = isHls
                    ? resolveActivityVideoSource({
                        hlsReady: false,
                        orgUuid: resolvedOrgUuid,
                        courseUuid: course?.course_uuid,
                        activityUuid: activity.activity_uuid,
                        filename: activity.content?.filename,
                      }).src
                    : undefined
                  // Ready AI caption tracks attach to either source (HLS or MP4).
                  const captions = resolveActivityCaptions(activity, {
                    orgUuid: resolvedOrgUuid,
                    courseUuid: course?.course_uuid,
                    activityUuid: activity.activity_uuid,
                  })
                  return src ? (
                    <LearnHousePlayer
                      key={src}
                      src={src}
                      title={activity.name}
                      preload="auto"
                      posterImageUrl={courseThumb}
                      thumbnailUrl={thumbnailUrl}
                      ambient
                      prevItem={prevItem}
                      nextItem={nextItem}
                      isHls={isHls}
                      fallbackSrc={fallbackSrc}
                      // Lessons start playing on their own, unless the author
                      // picked a thumbnail: then it shows until play is pressed
                      // (or the author turned autoplay on).
                      details={{ ...details, autoplay: thumbnailUrl ? !!details?.autoplay : true }}
                      thumbnails={thumbnails}
                      captions={captions}
                      chapters={chapters}
                      onVideoElement={setVideoEl}
                      resumeKey={resumeKey}
                    />
                  ) : null
                })()}
              </div>
              {chapters.length > 0 && (
                <VideoChapters
                  chapters={chapters}
                  video={videoEl}
                  heading={t('activities.video_chapters', 'Chapters')}
                  thumbnails={
                    hlsReady
                      ? resolveHlsThumbnails(activity, {
                          orgUuid: resolvedOrgUuid,
                          courseUuid: course?.course_uuid,
                          activityUuid: activity.activity_uuid,
                        })
                      : null
                  }
                />
              )}
              {hostedCaptions.length > 0 && (
                <React.Suspense fallback={null}>
                  <VideoTranscript captions={hostedCaptions} video={videoEl} />
                </React.Suspense>
              )}
            </div>
          )}
          {activity.activity_sub_type === 'SUBTYPE_VIDEO_YOUTUBE' && !isYouTube && (
            <div className="w-full">
              <div className="lh-video-frame relative w-full aspect-video overflow-hidden rounded-[20px] bg-neutral-900 ring-1 ring-white/10 max-sm:rounded-none max-sm:ring-0">
                <React.Suspense fallback={<div className="absolute inset-0 animate-pulse bg-neutral-900 motion-reduce:animate-none" />}>
                  <ExternalVideoPlayer
                    provider={externalType}
                    coverUrl={thumbnailUrl}
                    url={activity.content?.uri || ''}
                    title={activity.name}
                    startTime={details?.startTime || 0}
                    endTime={activity.details?.endTime ?? null}
                    autoplay={!!activity.details?.autoplay}
                    muted={!!activity.details?.muted}
                    resumeAt={externalResume}
                    playbackRate={readPlaybackRate()}
                    activityUuid={activity.activity_uuid}
                    onProgress={(time, duration) => {
                      reportProgress(time, duration)
                      saveResume(time, duration)
                    }}
                    onEnded={() => {
                      completeProgress()
                      clearSavedPosition(resumeKey)
                    }}
                    onRateChange={savePlaybackRate}
                    onReady={onExternalReady}
                  />
                  {/* Inside the boundary: the saved position is read in the
                      browser only, so the server never renders the chip. */}
                  <ResumeChip seconds={externalChip} onStartOver={startOver} />
                </React.Suspense>
              </div>
            </div>
          )}
          {activity.activity_sub_type === 'SUBTYPE_VIDEO_YOUTUBE' && isYouTube && (
            <div className="w-full">
              <div className="lh-video-frame relative w-full aspect-video overflow-hidden rounded-[20px] ring-1 ring-white/10 max-sm:rounded-none max-sm:ring-0">
                <YouTubeFacade
                  videoId={videoId}
                  title={activity.name}
                  imageUrl={thumbnailUrl}
                  playLabel={activity.name ? `${t('activities.play_video', 'Play video')}: ${activity.name}` : t('activities.play_video', 'Play video')}
                  eager={!!activity.details?.autoplay}
                  playerVars={{
                    mute: activity.details?.muted ? 1 : 0,
                    start: activity.details?.startTime || 0,
                    end: activity.details?.endTime || undefined,
                    controls: 1,
                    modestbranding: 1,
                    rel: 0,
                  }}
                  onReady={(event) => {
                    const resume = resumePosition(readSavedPosition(resumeKey), {
                      startTime: activity.details?.startTime,
                      endTime: activity.details?.endTime,
                    })
                    if (resume != null) {
                      event.target.seekTo(resume, true)
                      setResumedAt(resume)
                    } else if (activity.details?.startTime) {
                      event.target.seekTo(activity.details.startTime, true)
                    }
                    const rate = readPlaybackRate()
                    if (rate) event.target.setPlaybackRate?.(rate)
                    externalControls.current = { getTime: async () => null, seek: (s) => event.target?.seekTo?.(s, true) }
                    // Timestamped notes read and seek this player.
                    youtubeClockOff.current?.()
                    youtubeClockOff.current = registerVideoClock({
                      getTime: () => Promise.resolve(event.target?.getCurrentTime?.()).then((v) => (Number.isFinite(Number(v)) ? Number(v) : null)).catch(() => null),
                      seek: (s) => event.target?.seekTo?.(s, true),
                    })
                  }}
                  onStateChange={onYoutubeStateChange}
                  onPlaybackRateChange={(event) => savePlaybackRate(Number(event.data))}
                />
                <ResumeChip seconds={resumedAt} onStartOver={startOver} />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}

export default VideoActivity
