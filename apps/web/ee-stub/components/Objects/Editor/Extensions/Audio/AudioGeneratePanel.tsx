// Generating audio requires Enterprise Edition.
interface AudioGeneratePanelProps {
  activityUuid: string
  accessToken?: string
  onGenerated: (_object: any) => void
  onError: (_message: string | null) => void
}

export const canGenerateAudio = false

export default function AudioGeneratePanel(_props: AudioGeneratePanelProps) {
  return null
}
