// OSS stub: generating chapters requires Enterprise Edition.
export interface ChaptersMeta {
  status?: string
  items?: { start: number; title: string }[]
  error?: string
}

export default function ChaptersSettings(_props: {
  activityUuid: string
  accessToken: string
  initial?: ChaptersMeta | null
  hasCaptions: boolean
}) {
  return null
}
