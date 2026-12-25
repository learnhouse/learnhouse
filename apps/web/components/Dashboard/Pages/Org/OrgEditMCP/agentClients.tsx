'use client'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowUpRight, Info, Plug } from '@phosphor-icons/react'
import { buttonClass } from '@components/Dashboard/Shared/DashKit/DashKit'
import { CodeBlock, type CodeLang } from '@components/Dashboard/Pages/Org/Developers/devKit'
import { BrandLogo, brandName } from '@components/Dashboard/Pages/Integrations/brandLogos'

// The AI apps that connect to LearnHouse over MCP, with the steps of each one.
// One list for the Integrations page, Developers > MCP and account settings.

export const AGENTS = ['claude', 'chatgpt', 'claude_code', 'codex', 'vscode', 'cursor', 'other'] as const
export type Agent = (typeof AGENTS)[number]

const SERVER_NAME = 'learnhouse'

// Apps that run on their maker's servers can only reach a public address.
const NEEDS_PUBLIC_URL: readonly Agent[] = ['claude', 'chatgpt']

/** Opens the app where the connection is added, with the address filled in when the app supports it. */
function openLink(agent: Agent, url: string): string | null {
  switch (agent) {
    case 'claude':
      return 'https://claude.ai/customize/connectors'
    case 'chatgpt':
      return 'https://chatgpt.com/plugins'
    case 'vscode':
      return `vscode:mcp/install?${encodeURIComponent(JSON.stringify({ name: SERVER_NAME, type: 'http', url }))}`
    case 'cursor':
      return `cursor://anysphere.cursor-deeplink/mcp/install?name=${SERVER_NAME}&config=${encodeURIComponent(btoa(JSON.stringify({ url })))}`
    default:
      return null
  }
}

function snippet(agent: Agent, url: string): { title: string; code: string; lang: CodeLang } | null {
  switch (agent) {
    case 'claude_code':
      return { title: 'terminal', lang: 'bash', code: `claude mcp add --transport http ${SERVER_NAME} ${url}` }
    case 'codex':
      return { title: 'terminal', lang: 'bash', code: `codex mcp add ${SERVER_NAME} --url ${url}\ncodex mcp login ${SERVER_NAME}` }
    // Grok Build was called Cursor and still reads the same file.
    case 'cursor':
      return { title: '~/.cursor/mcp.json', lang: 'json', code: JSON.stringify({ mcpServers: { [SERVER_NAME]: { url } } }, null, 2) }
    default:
      return null
  }
}

function isPublicUrl(url: string): boolean {
  try {
    const { protocol, hostname } = new URL(url)
    return protocol === 'https:' && hostname !== 'localhost' && !hostname.endsWith('.localhost')
  } catch {
    return false
  }
}

export function useAgentName() {
  const { t } = useTranslation()
  return (agent: Agent) => (agent === 'other' ? t('dashboard.mcp.agents.other.name') : brandName(agent))
}

export function AgentMark({ agent, size = 18 }: { agent: Agent; size?: number }) {
  return agent === 'other' ? <Plug size={size} weight="fill" className="text-neutral-400" /> : <BrandLogo brand={agent} size={size} />
}

/** The mark of a connected app, from the name it registered with. */
export function agentFromClientName(name: string): Agent {
  const n = name.toLowerCase()
  if (n.includes('claude code')) return 'claude_code'
  if (n.includes('claude') || n.includes('anthropic')) return 'claude'
  if (n.includes('codex')) return 'codex'
  if (n.includes('chatgpt') || n.includes('openai')) return 'chatgpt'
  if (n.includes('visual studio code') || n.includes('vs code') || n.includes('vscode')) return 'vscode'
  if (n.includes('grok build') || n.includes('cursor')) return 'cursor'
  return 'other'
}

export function AgentPicker({ value, onChange }: { value: Agent; onChange: (_agent: Agent) => void }) {
  const { t } = useTranslation()
  const name = useAgentName()
  return (
    <div role="group" aria-label={t('dashboard.mcp.how_to')} className="flex flex-wrap gap-2">
      {AGENTS.map((agent) => (
        <button
          key={agent}
          type="button"
          aria-pressed={agent === value}
          onClick={() => onChange(agent)}
          className={`inline-flex items-center gap-2 h-9 ps-2.5 pe-3.5 rounded-xl text-[13px] font-medium whitespace-nowrap ring-inset transition-shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-500 ${
            agent === value ? 'text-neutral-900 ring-2 ring-neutral-900' : 'text-neutral-600 ring-1 ring-neutral-200 hover:text-neutral-900 hover:ring-neutral-300'
          }`}
        >
          <AgentMark agent={agent} />
          {name(agent)}
        </button>
      ))}
    </div>
  )
}

// Placeholder handed to i18next for {{url}} so each step can show the address
// as mono text instead of plain prose.
const URL_MARK = '⁣URL⁣'

export function AgentSteps({ agent, url }: { agent: Agent; url: string }) {
  const { t } = useTranslation()
  const name = useAgentName()
  const raw = t(`dashboard.mcp.agents.${agent}.steps`, { returnObjects: true, url: URL_MARK }) as unknown
  const steps = Array.isArray(raw) ? (raw as string[]) : []
  const note = t(`dashboard.mcp.agents.${agent}.note`, { defaultValue: '' })
  const href = url ? openLink(agent, url) : null
  const code = url ? snippet(agent, url) : null
  const external = !!href?.startsWith('https:')

  return (
    <div className="flex flex-col gap-4 min-w-0">
      <ol className="flex flex-col gap-3">
        {steps.map((step, i) => (
          <li key={i} className="flex items-start gap-3">
            <span className="mt-px w-5 h-5 rounded-full bg-neutral-100 text-neutral-700 text-[11px] font-semibold flex items-center justify-center shrink-0 tabular-nums">
              {i + 1}
            </span>
            <span className="text-sm text-neutral-700 leading-relaxed min-w-0">
              {step.split(URL_MARK).map((part, j) => (
                <React.Fragment key={j}>
                  {j > 0 && (
                    <code dir="ltr" className="font-mono text-[12px] text-neutral-800 bg-neutral-100 rounded px-1 py-0.5 break-all">
                      {url || '…'}
                    </code>
                  )}
                  {part}
                </React.Fragment>
              ))}
            </span>
          </li>
        ))}
      </ol>
      {href && (
        <a
          href={href}
          target={external ? '_blank' : undefined}
          rel={external ? 'noopener noreferrer' : undefined}
          className={buttonClass('primary', 'md', 'w-fit')}
        >
          {t(external ? 'dashboard.mcp.open_app' : 'dashboard.mcp.add_to_app', { app: name(agent) })}
          {external && <ArrowUpRight size={13} className="rtl:-scale-x-100" />}
        </a>
      )}
      {code && <CodeBlock key={agent} title={code.title} tabs={[{ key: agent, label: code.title, code: code.code, lang: code.lang }]} />}
      {url && NEEDS_PUBLIC_URL.includes(agent) && !isPublicUrl(url) ? (
        <Hint>{t('dashboard.mcp.needs_public_url', { app: name(agent) })}</Hint>
      ) : (
        note && <Hint>{note}</Hint>
      )}
    </div>
  )
}

function Hint({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-2 text-xs text-neutral-500 leading-relaxed">
      <Info size={14} className="shrink-0 mt-0.5 text-neutral-400" />
      {children}
    </p>
  )
}
