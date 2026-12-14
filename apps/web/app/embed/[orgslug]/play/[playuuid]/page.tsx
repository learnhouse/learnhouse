import { notFound } from 'next/navigation'
import { embedIdFromParam } from '@/lib/embed/embedIds'
import PlayEmbedClient from './PlayEmbedClient'

type PageProps = { params: Promise<{ orgslug: string; playuuid: string }> }

// A play alone, for lessons that show it inline and for any site that frames it.
export default async function PlayEmbedPage({ params }: PageProps) {
  const { playuuid } = await params
  const playgroundUuid = embedIdFromParam(playuuid)
  if (!playgroundUuid) notFound()
  return <PlayEmbedClient playgroundUuid={playgroundUuid} />
}
