// OSS stub: AI grading requires Enterprise Edition.
export type AIGradingMode = 'OFF' | 'SUGGEST' | 'AUTO'

export function AIGradingSection(_props: {
  mode: AIGradingMode
  instructions: string
  taskInstructions: Record<string, string>
  tasks: any[]
  onChange: (_field: string, _value: unknown) => void
}) {
  return null
}
