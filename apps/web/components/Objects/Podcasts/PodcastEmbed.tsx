'use client'

// A podcast on its own, for the podcast embed (/embed/{org}/podcast/{uuid}):
// what a lesson shows inline, and what any site can frame. Its cover and name,
// a player, and the episodes in order; no site chrome, nothing that links to
// other pages of the site.

import React, { useEffect, useState } from 'react'
import Image from 'next/image'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { Headphones } from '@phosphor-icons/react'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import { usePlan } from '@components/Hooks/usePlan'
import { brandsEmbeddedPages } from '@/lib/branding'
import { COPYRIGHT } from '@/lib/copyright'
import lrnTextLogo from '@public/lrn-text.svg'
import ThumbnailImage from '@components/Objects/Thumbnails/ThumbnailImage'
import InlineAudioPlayer from '@components/Objects/Media/InlineAudioPlayer'
import { getPodcastMeta, type PodcastEpisode } from '@services/podcasts/podcasts'
import { getPodcastAudioStreamUrl } from '@services/media/media'
import { formatLength, podcastCover } from '@components/Objects/Podcasts/podcastUi'

/** Episodes a listener can play, in the podcast's order. */
export function playableEpisodes(episodes: PodcastEpisode[] | null | undefined): PodcastEpisode[] {
  return (episodes ?? [])
    .filter((e) => e.published !== false && !!e.audio_file)
    .sort((a, b) => (a.order ?? 0) - (b.order ?? 0) || (a.episode_number ?? 0) - (b.episode_number ?? 0))
}

export default function PodcastEmbed({ podcastUuid, onUnavailable }: { podcastUuid: string; onUnavailable?: () => void }) {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const org = useOrg() as any
  const plan = usePlan()
  const token: string | undefined = session?.data?.tokens?.access_token
  const [picked, setPicked] = useState<{ uuid: string; play: boolean } | null>(null)

  const metaQuery = useQuery({
    queryKey: ['podcasts', 'embed', podcastUuid, !!token],
    queryFn: () => getPodcastMeta(`podcast_${podcastUuid}`, null, token),
    retry: false,
    staleTime: 60_000,
  })
  const podcast = metaQuery.data?.podcast
  const failed = metaQuery.isError || (metaQuery.isSuccess && !podcast)

  useEffect(() => {
    if (failed) onUnavailable?.()
  }, [failed, onUnavailable])

  if (metaQuery.isLoading) return <div className="h-40 animate-pulse bg-neutral-50" aria-busy="true" />
  if (failed || !podcast) return null

  const episodes = playableEpisodes(metaQuery.data?.episodes)
  const current = episodes.find((e) => e.episode_uuid === picked?.uuid) ?? episodes[0]
  const cover = podcastCover(org?.org_uuid, podcast)
  const src =
    current && org?.org_uuid
      ? getPodcastAudioStreamUrl(org.org_uuid, podcast.podcast_uuid, current.episode_uuid, current.audio_file)
      : null

  return (
    <div className="bg-white">
      <div className="flex items-center gap-4 p-4 sm:p-5">
        <span className="relative flex size-16 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-neutral-100 text-neutral-400 ring-1 ring-black/5">
          {cover ? (
            <ThumbnailImage src={cover} alt="" className="absolute inset-0 h-full w-full object-cover" />
          ) : (
            <Headphones size={26} weight="duotone" />
          )}
        </span>
        <div className="min-w-0">
          <p className="text-xs font-bold uppercase tracking-wider text-neutral-400">{t('podcasts.listen.eyebrow')}</p>
          <h2 className="truncate text-lg font-bold leading-tight text-neutral-900" dir="auto">{podcast.name}</h2>
          <p className="mt-0.5 text-xs text-neutral-500">{t('podcasts.listen.episode_count', { count: episodes.length })}</p>
        </div>
        {brandsEmbeddedPages(plan) && (
          <a
            data-lh-badge=""
            href="https://www.learnhouse.app/?source=in-app"
            target="_blank"
            rel="noopener noreferrer"
            title={COPYRIGHT}
            className="ms-auto flex shrink-0 items-center gap-1.5 self-start rounded-lg bg-neutral-50 px-2.5 py-1.5 text-[11px] font-semibold text-neutral-500 transition-colors hover:bg-neutral-100"
          >
            <span className="max-sm:hidden">{t('common.made_with')}</span>
            <Image unoptimized src={lrnTextLogo} alt="LearnHouse" width={74} />
          </a>
        )}
      </div>

      {current && src && (
        <div className="px-4 pb-3 sm:px-5">
          <InlineAudioPlayer key={current.episode_uuid} src={src} title={current.title} autoPlay={!!picked?.play} />
        </div>
      )}

      {episodes.length === 0 ? (
        <p className="border-t border-neutral-100 px-5 py-6 text-center text-sm text-neutral-500">{t('podcasts.no_episodes')}</p>
      ) : (
        <ol className="max-h-[360px] divide-y divide-neutral-100 overflow-y-auto border-t border-neutral-100">
          {episodes.map((episode, index) => {
            const active = episode.episode_uuid === current?.episode_uuid
            return (
              <li key={episode.episode_uuid}>
                <button
                  type="button"
                  onClick={() => setPicked({ uuid: episode.episode_uuid, play: true })}
                  aria-current={active ? 'true' : undefined}
                  aria-label={t('podcasts.listen.play_episode', { title: episode.title })}
                  className={`flex w-full items-center gap-3 px-4 py-2.5 text-start transition-colors sm:px-5 ${active ? 'bg-neutral-50' : 'hover:bg-neutral-50'}`}
                >
                  <span className={`w-6 shrink-0 text-center text-xs tabular-nums ${active ? 'font-bold text-neutral-900' : 'text-neutral-400'}`}>
                    {index + 1}
                  </span>
                  <span className={`min-w-0 flex-1 truncate text-sm ${active ? 'font-semibold text-neutral-900' : 'text-neutral-700'}`} dir="auto">
                    {episode.title}
                  </span>
                  {episode.duration_seconds > 0 && (
                    <span className="shrink-0 text-xs tabular-nums text-neutral-400">{formatLength(episode.duration_seconds, t)}</span>
                  )}
                </button>
              </li>
            )
          })}
        </ol>
      )}
    </div>
  )
}
