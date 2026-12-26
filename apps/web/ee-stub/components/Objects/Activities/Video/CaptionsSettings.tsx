// OSS stub: generating captions requires Enterprise Edition.
export interface CaptionsValue {
  enabled: boolean
  sourceLang: string
  languages: { code: string; label: string; status?: string }[]
}

export const EMPTY_CAPTIONS: CaptionsValue = { enabled: false, sourceLang: 'auto', languages: [] }

export default function CaptionsSettings(_props: {
  value: CaptionsValue
  onChange: (_value: CaptionsValue) => void
  status?: string | null
}) {
  return null
}
