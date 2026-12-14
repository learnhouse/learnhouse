import { notFound } from 'next/navigation'
import { embedIdFromParam } from '@/lib/embed/embedIds'
import PodcastEmbedClient from './PodcastEmbedClient'

type PageProps = { params: Promise<{ orgslug: string; podcastuuid: string }> }

// A podcast alone, for lessons that show it inline and for any site that frames it.
export default async function PodcastEmbedPage({ params }: PageProps) {
  const { podcastuuid } = await params
  const id = embedIdFromParam(podcastuuid)
  if (!id) notFound()
  return <PodcastEmbedClient podcastUuid={id.replace(/^podcast_/, '')} />
}
