'use client'
/*
 Selection menu: appears over selected text in the activity editor.

   Turn into ▾ · B I U S </> · link · Color ▾ · Effects ▾ · Comment · AI ▾ · ⋯

 Same 32px buttons, 16px icons and soft active pill as the toolbar. All
 panels open INSIDE the bubble element (no portals), so focus never leaves
 the menu and Tiptap's BubbleMenu doesn't hide it mid-use. Escape closes a
 panel, then the menu. On phones the row scrolls sideways.

 The AI button and its panel come from the edition in use (useSelectionAI).
*/
import React from 'react'
import { BubbleMenu } from '@tiptap/react/menus'
import { useEditorState } from '@tiptap/react'
import { NodeSelection } from '@tiptap/pm/state'
import {
  ArrowSquareOut,
  CaretDown,
  ChatCircleText,
  Check,
  Code,
  CodeBlock,
  Copy,
  DotsThree,
  Eraser,
  Info,
  Keyboard,
  Link as LinkIcon,
  LinkBreak,
  ListBullets,
  ListNumbers,
  MagnifyingGlass,
  Paragraph,
  Quotes,
  PaintBrush,
  TextAa,
  TextB,
  TextHOne,
  TextHThree,
  TextHTwo,
  TextItalic,
  TextStrikethrough,
  TextSubscript,
  TextSuperscript,
  TextUnderline,
  EyeSlash,
  BookOpenText,
  Sigma,
} from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import toast from 'react-hot-toast'
import { buttonClass } from '@components/Dashboard/Shared/DashKit/buttons'
import { cn } from '@/lib/utils'
import { HIGHLIGHT_STYLES, TEXT_COLORS, TEXT_EFFECTS, type HighlightStyle, type TextColor, type TextEffect } from '../marks/textMarks'
import { useSelectionAI } from '@ee/components/Objects/Editor/Blocks/bubble/useSelectionAI'
import { countWords, passageLink } from './selectionTools'
import { ACTIVE, BTN, ITEM, PANEL } from './bubbleStyles'
import { ALIGN_ICON, AlignPanel, canAlignText, canMakeInlineMath, selectionTextAlign, selectionToInlineMath } from './bubbleUpgrades'

const SWATCH: Record<TextColor, string> = {
  gray: '#737373', red: '#dc2626', orange: '#ea580c', amber: '#d97706', green: '#16a34a',
  teal: '#0d9488', blue: '#2563eb', purple: '#7c3aed', pink: '#db2777',
}
const SWATCH_BG: Record<TextColor, string> = {
  gray: '#e5e5e5', red: '#fecaca', orange: '#fed7aa', amber: '#fde68a', green: '#bbf7d0',
  teal: '#99f6e4', blue: '#bfdbfe', purple: '#ddd6fe', pink: '#fbcfe8',
}

type Panel = null | 'turn' | 'link' | 'color' | 'effects' | 'ai' | 'more' | 'align'

function Btn({ label, active, onClick, children, className, shortcut }: {
  label: string
  active?: boolean
  onClick: () => void
  children: React.ReactNode
  className?: string
  shortcut?: string
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={shortcut ? `${label} (${shortcut})` : label}
      aria-pressed={active ?? undefined}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      className={cn(BTN, active && ACTIVE, className)}
    >
      {children}
    </button>
  )
}

function Divider() {
  return <span aria-hidden className="mx-0.5 h-5 w-px shrink-0 bg-neutral-200" />
}

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
const MOD = isMac ? '⌘' : 'Ctrl+'

// `allowAI={false}`: the learner page's light editor (contributions), where
// a learner's suggestion must not spend the org's AI credits.
export default function SelectionBubble({ editor, activity, course, allowAI = true }: { editor: any; activity: any; course?: any; allowAI?: boolean }) {
  const { t } = useTranslation()
  const [panel, setPanel] = React.useState<Panel>(null)
  const [linkDraft, setLinkDraft] = React.useState('')
  const [noteDraft, setNoteDraft] = React.useState('')
  const [hlStyle, setHlStyle] = React.useState<HighlightStyle>('fill')
  const selectionAI = useSelectionAI({ editor, activity, allowAI, open: panel === 'ai', setOpen: (on) => setPanel(on ? 'ai' : null) })
  const rootRef = React.useRef<HTMLDivElement>(null)

  const state = useEditorState({
    editor,
    selector: ({ editor: e }: any) => {
      if (!e) return null
      const { from, to } = e.state.selection
      let level = 0
      for (let l = 1; l <= 3; l++) if (e.isActive('heading', { level: l })) level = l
      return {
        bold: e.isActive('bold'), italic: e.isActive('italic'), underline: e.isActive('underline'), strike: e.isActive('strike'),
        code: e.isActive('code'), link: e.isActive('link'), sup: e.isActive('superscript'), sub: e.isActive('subscript'),
        kbd: e.isActive('kbd'), spoiler: e.isActive('spoiler'), definition: e.isActive('definition'),
        color: e.getAttributes('textColor').color || null, highlight: e.isActive('highlight') ? e.getAttributes('highlight') : null,
        effect: e.getAttributes('textEffect').effect || null,
        href: e.getAttributes('link').href || '', note: e.getAttributes('definition').note || '',
        level, bullet: e.isActive('bulletList'), ordered: e.isActive('orderedList'), quote: e.isActive('blockquote'),
        codeBlock: e.isActive('codeBlock'), callout: e.isActive('callout'),
        text: e.state.doc.textBetween(from, to, ' ', ' '),
        hasComments: typeof e.storage?.comment?.onShortcut === 'function',
        canAlign: canAlignText(e), textAlign: selectionTextAlign(e), canMath: canMakeInlineMath(e),
      }
    },
  })

  // Close panels when the selection moves elsewhere.
  const selKey = state ? `${editor?.state.selection.from}-${editor?.state.selection.to}` : ''
  React.useEffect(() => {
    if (panel !== 'ai') setPanel(null)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selKey])

  if (!editor || !state) return null

  const chain = () => editor.chain().focus()
  const togglePanel = (p: Panel) => setPanel((cur) => (cur === p ? null : p))
  const words = countWords(state.text)

  const applyLink = () => {
    const raw = linkDraft.trim()
    if (!raw) {
      chain().extendMarkRange('link').unsetLink().run()
    } else {
      const href = /^[a-z][a-z0-9+.-]*:/i.test(raw) ? raw : `https://${raw}`
      if (!/^(https?:|mailto:)/i.test(href)) {
        toast.error(t('editor.blocks_v2.errors.url', 'That doesn’t look like a web link.'))
        return
      }
      chain().extendMarkRange('link').setLink({ href, target: '_blank', rel: 'noopener noreferrer' }).run()
    }
    setPanel(null)
  }

  const turnInto = (kind: string) => {
    const c = chain()
    switch (kind) {
      case 'paragraph': c.clearNodes().run(); break
      case 'h1': c.setHeading({ level: 1 }).run(); break
      case 'h2': c.setHeading({ level: 2 }).run(); break
      case 'h3': c.setHeading({ level: 3 }).run(); break
      case 'quote': c.clearNodes().toggleBlockquote().run(); break
      case 'bullet': c.toggleBulletList().run(); break
      case 'ordered': c.toggleOrderedList().run(); break
      case 'code': c.clearNodes().toggleCodeBlock().run(); break
      case 'callout': c.clearNodes().wrapIn('callout', { type: 'info' }).run(); break
    }
    setPanel(null)
  }

  const turnOptions = [
    { id: 'paragraph', label: t('editor.toolbar.paragraph', 'Paragraph'), icon: <Paragraph size={16} />, active: !state.level && !state.bullet && !state.ordered && !state.quote && !state.codeBlock },
    { id: 'h1', label: t('editor.toolbar.heading1', 'Heading 1'), icon: <TextHOne size={16} />, active: state.level === 1 },
    { id: 'h2', label: t('editor.toolbar.heading2', 'Heading 2'), icon: <TextHTwo size={16} />, active: state.level === 2 },
    { id: 'h3', label: t('editor.toolbar.heading3', 'Heading 3'), icon: <TextHThree size={16} />, active: state.level === 3 },
    { id: 'quote', label: t('editor.blocks_v2.quote', 'Quote'), icon: <Quotes size={16} />, active: state.quote },
    { id: 'callout', label: t('editor.blocks.callout', 'Callout'), icon: <Info size={16} />, active: state.callout },
    { id: 'bullet', label: t('editor.toolbar.bullet_list', 'Bullet list'), icon: <ListBullets size={16} />, active: state.bullet },
    { id: 'ordered', label: t('editor.toolbar.ordered_list', 'Numbered list'), icon: <ListNumbers size={16} />, active: state.ordered },
    { id: 'code', label: t('editor.toolbar.code_block', 'Code block'), icon: <CodeBlock size={16} />, active: state.codeBlock },
  ]
  const currentTurn = turnOptions.find((o) => o.active && o.id !== 'paragraph') ?? turnOptions[0]

  const effectLabel = (e: TextEffect) => t(`editor.blocks_v2.effects.${e.replace('-', '_')}`, {
    'gradient-sunset': 'Sunset gradient', 'gradient-ocean': 'Ocean gradient', 'gradient-aurora': 'Aurora gradient',
    glow: 'Glow', wavy: 'Wavy underline', dotted: 'Dotted underline', smallcaps: 'Small caps', large: 'Large', xlarge: 'Extra large',
  }[e])
  const colorLabel = (c: TextColor) => t(`editor.blocks_v2.colors.${c}`, c.charAt(0).toUpperCase() + c.slice(1))
  const learnerUrl = () => {
    const c = String(course?.course_uuid || '').replace(/^course_/, '')
    const a = String(activity?.activity_uuid || '').replace(/^activity_/, '')
    return `${window.location.origin}/course/${c}/activity/${a}`
  }

  return (
    <BubbleMenu
      editor={editor}
      pluginKey="lhSelectionBubble"
      updateDelay={120}
      options={{ placement: 'top', offset: 8, flip: true, shift: { padding: 8 } } as any}
      shouldShow={({ editor: e, state: s, from, to }: any) => {
        if (!e.isEditable || from === to) return false
        if (s.selection instanceof NodeSelection) return false
        if (e.isActive('codeBlock') || e.isActive('blockCode')) return false
        if (!s.doc.textBetween(from, to).trim()) return false
        const inMenu = rootRef.current?.contains(document.activeElement)
        return e.view.hasFocus() || !!inMenu
      }}
      className="z-[var(--z-editor-bubble)]"
    >
      <div
        ref={rootRef}
        data-lh-selection-bubble=""
        role="toolbar"
        aria-label={t('editor.blocks_v2.selection_menu', 'Selection')}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault()
            if (panel) setPanel(null)
            else editor.commands.focus()
          }
        }}
        className="relative"
      >
        <div className="flex max-w-[calc(100vw-16px)] items-center gap-0.5 overflow-x-auto rounded-xl bg-white p-1 shadow-[0_8px_24px_rgba(0,0,0,0.1),0_0_0_1px_rgba(0,0,0,0.08)] scrollbar-hide">
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => togglePanel('turn')}
            aria-haspopup="menu"
            aria-expanded={panel === 'turn'}
            className={cn(BTN, 'ps-2', panel === 'turn' && ACTIVE)}
          >
            <span className="max-w-[96px] truncate">{currentTurn.label}</span>
            <CaretDown size={11} className="text-neutral-400" />
          </button>
          <Divider />
          <Btn label={t('editor.toolbar.bold', 'Bold')} shortcut={`${MOD}B`} active={state.bold} onClick={() => chain().toggleBold().run()}><TextB size={16} /></Btn>
          <Btn label={t('editor.toolbar.italic', 'Italic')} shortcut={`${MOD}I`} active={state.italic} onClick={() => chain().toggleItalic().run()}><TextItalic size={16} /></Btn>
          <Btn label={t('editor.blocks_v2.underline', 'Underline')} shortcut={`${MOD}U`} active={state.underline} onClick={() => chain().toggleUnderline().run()}><TextUnderline size={16} /></Btn>
          <Btn label={t('editor.toolbar.strikethrough', 'Strikethrough')} active={state.strike} onClick={() => chain().toggleStrike().run()}><TextStrikethrough size={16} /></Btn>
          <Btn label={t('editor.blocks_v2.inline_code', 'Inline code')} active={state.code} onClick={() => chain().toggleCode().run()}><Code size={16} /></Btn>
          <Btn
            label={t('editor.toolbar.link', 'Link')}
            active={state.link || panel === 'link'}
            onClick={() => {
              setLinkDraft(state.href)
              togglePanel('link')
            }}
          >
            <LinkIcon size={16} className="text-blue-500" />
          </Btn>
          {state.canMath && (
            <Btn label={t('editor.blocks_v2.inline_math.make', 'Math')} onClick={() => { setPanel(null); selectionToInlineMath(editor) }}>
              <Sigma size={16} />
            </Btn>
          )}
          <Divider />
          {state.canAlign && (() => {
            const AlignIcon = ALIGN_ICON[state.textAlign ?? 'start']
            return (
              <Btn label={t('editor.blocks_v2.align.label', 'Text alignment')} active={!!state.textAlign || panel === 'align'} onClick={() => togglePanel('align')}>
                <AlignIcon size={16} className="rtl:-scale-x-100" />
                <CaretDown size={10} className="text-neutral-400" />
              </Btn>
            )
          })()}
          <Btn label={t('editor.blocks_v2.color', 'Color')} active={!!state.color || !!state.highlight || panel === 'color'} onClick={() => togglePanel('color')}>
            <span className="flex flex-col items-center leading-none">
              <span className="text-[13px] font-semibold" style={{ color: state.color ? SWATCH[state.color as TextColor] : undefined }}>A</span>
              <span className="mt-0.5 h-[3px] w-3.5 rounded-full" style={{ background: state.highlight ? SWATCH_BG[(state.highlight.color as TextColor) || 'amber'] : state.color ? SWATCH[state.color as TextColor] : '#d4d4d4' }} />
            </span>
            <CaretDown size={10} className="text-neutral-400" />
          </Btn>
          <Btn label={t('editor.blocks_v2.effects_menu', 'Effects')} active={!!state.effect || state.spoiler || state.definition || state.kbd || panel === 'effects'} onClick={() => { setNoteDraft(state.note); togglePanel('effects') }}>
            <PaintBrush size={16} className="text-fuchsia-600" />
            <CaretDown size={10} className="text-neutral-400" />
          </Btn>
          {state.hasComments && (
            <>
              <Divider />
              <Btn
                label={t('editor.blocks_v2.comment', 'Comment')}
                shortcut={`${MOD}${isMac ? '⌥' : 'Alt+'}M`}
                onClick={() => {
                  setPanel(null)
                  editor.storage.comment.onShortcut?.()
                }}
                className="px-2"
              >
                <ChatCircleText size={16} className="text-amber-500" />
                <span className="max-sm:hidden">{t('editor.blocks_v2.comment', 'Comment')}</span>
              </Btn>
            </>
          )}
          {selectionAI.button && (
            <>
              <Divider />
              {selectionAI.button}
            </>
          )}
          <Divider />
          <Btn label={t('editor.blocks_v2.more', 'More')} active={panel === 'more'} onClick={() => togglePanel('more')}><DotsThree size={18} weight="bold" /></Btn>
        </div>

        {panel === 'turn' && (
          <div role="menu" className={cn(PANEL, 'start-0 w-[220px]')}>
            {turnOptions.map((o) => (
              <button key={o.id} type="button" role="menuitemradio" aria-checked={o.active} onMouseDown={(e) => e.preventDefault()} onClick={() => turnInto(o.id)} className={cn(ITEM, o.active && 'bg-neutral-100')}>
                <span className="text-neutral-500">{o.icon}</span>
                <span className="flex-1">{o.label}</span>
                {o.active && <Check size={13} className="text-neutral-500" />}
              </button>
            ))}
          </div>
        )}

        {panel === 'align' && (
          <AlignPanel editor={editor} current={state.textAlign} className={cn(PANEL, 'start-0 w-[200px]')} itemClass={ITEM} onDone={() => setPanel(null)} />
        )}

        {panel === 'link' && (
          <form
            className={cn(PANEL, 'start-0 flex w-[320px] items-center gap-1')}
            onSubmit={(e) => {
              e.preventDefault()
              applyLink()
            }}
          >
            <input
              autoFocus
              value={linkDraft}
              onChange={(e) => setLinkDraft(e.target.value)}
              inputMode="url"
              placeholder={t('editor.blocks_v2.paste_link', 'Paste a link…')}
              aria-label={t('editor.toolbar.link', 'Link')}
              className="h-8 min-w-0 flex-1 rounded-lg bg-neutral-100/80 px-2.5 text-[13px] outline-none placeholder:text-neutral-400 focus:bg-neutral-100"
            />
            <button type="submit" aria-label={t('editor.blocks.common.apply', 'Apply')} className={BTN}><Check size={15} weight="bold" /></button>
            {state.href && (
              <>
                <a href={state.href} target="_blank" rel="noopener noreferrer" aria-label={t('editor.blocks_v2.open_link', 'Open link')} title={t('editor.blocks_v2.open_link', 'Open link')} className={BTN}><ArrowSquareOut size={15} /></a>
                <button type="button" aria-label={t('editor.blocks_v2.unlink', 'Remove link')} title={t('editor.blocks_v2.unlink', 'Remove link')} onClick={() => { chain().extendMarkRange('link').unsetLink().run(); setPanel(null) }} className={BTN}><LinkBreak size={15} /></button>
              </>
            )}
          </form>
        )}

        {panel === 'color' && (
          <div className={cn(PANEL, 'start-0 w-[260px] p-2.5')}>
            <div className="mb-1.5 text-[11px] font-medium text-neutral-400">{t('editor.blocks_v2.text_color', 'Text color')}</div>
            <div className="flex flex-wrap gap-1">
              <button type="button" aria-label={t('editor.blocks_v2.default_color', 'Default')} title={t('editor.blocks_v2.default_color', 'Default')} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().unsetTextColor().run()} className={cn('flex h-7 w-7 items-center justify-center rounded-md text-[13px] font-semibold ring-1 ring-inset ring-neutral-200 hover:bg-neutral-50', !state.color && 'ring-2 ring-neutral-900')}>A</button>
              {TEXT_COLORS.map((c) => (
                <button key={c} type="button" aria-label={colorLabel(c)} title={colorLabel(c)} aria-pressed={state.color === c} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().setTextColor(c).run()} className={cn('flex h-7 w-7 items-center justify-center rounded-md text-[13px] font-semibold ring-1 ring-inset ring-neutral-200 hover:bg-neutral-50', state.color === c && 'ring-2 ring-neutral-900')} style={{ color: SWATCH[c] }}>A</button>
              ))}
            </div>
            <div className="mb-1.5 mt-3 flex items-center justify-between">
              <span className="text-[11px] font-medium text-neutral-400">{t('editor.blocks_v2.highlight', 'Highlight')}</span>
              <div className="flex rounded-md bg-neutral-100 p-0.5" role="radiogroup" aria-label={t('editor.blocks_v2.highlight_style', 'Highlight style')}>
                {HIGHLIGHT_STYLES.map((s) => (
                  <button key={s} type="button" role="radio" aria-checked={hlStyle === s} onMouseDown={(e) => e.preventDefault()} onClick={() => setHlStyle(s)} className={cn('h-6 rounded px-1.5 text-[11px] font-medium', hlStyle === s ? 'bg-white text-neutral-900 shadow-[0_0_0_1px_var(--lhb-border,rgba(0,0,0,0.06))]' : 'text-neutral-500')}>
                    {t(`editor.blocks_v2.highlight_styles.${s}`, { fill: 'Fill', marker: 'Marker', underline: 'Underline' }[s])}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap gap-1">
              <button type="button" aria-label={t('editor.blocks_v2.no_highlight', 'No highlight')} title={t('editor.blocks_v2.no_highlight', 'No highlight')} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().unsetHighlight().run()} className={cn('flex h-7 w-7 items-center justify-center rounded-md ring-1 ring-inset ring-neutral-200 hover:bg-neutral-50', !state.highlight && 'ring-2 ring-neutral-900')}><Eraser size={13} className="text-neutral-400" /></button>
              {TEXT_COLORS.map((c) => (
                <button key={c} type="button" aria-label={`${t('editor.blocks_v2.highlight', 'Highlight')}: ${colorLabel(c)}`} title={colorLabel(c)} aria-pressed={state.highlight?.color === c} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().setHighlight({ color: c, style: hlStyle }).run()} className={cn('h-7 w-7 rounded-md ring-1 ring-inset ring-black/5', state.highlight?.color === c && 'ring-2 ring-neutral-900')} style={{ background: SWATCH_BG[c] }} />
              ))}
            </div>
          </div>
        )}

        {panel === 'effects' && (
          <div className={cn(PANEL, 'start-0 w-[300px] p-2')}>
            <div className="grid grid-cols-3 gap-1">
              {TEXT_EFFECTS.map((e) => (
                <button
                  key={e}
                  type="button"
                  aria-pressed={state.effect === e}
                  onMouseDown={(ev) => ev.preventDefault()}
                  onClick={() => (state.effect === e ? chain().unsetTextEffect().run() : chain().setTextEffect(e).run())}
                  className={cn('ProseMirror flex h-12 flex-col items-center justify-center gap-0.5 rounded-lg px-1 text-center ring-1 ring-inset ring-neutral-200 hover:bg-neutral-50', state.effect === e && 'ring-2 ring-neutral-900')}
                >
                  <span className={cn('lh-fx text-[14px] font-semibold leading-none', `lh-fx-${e}`, e === 'xlarge' && '!text-[17px]', e === 'large' && '!text-[15px]')}>Aa</span>
                  <span className="truncate text-[10px] text-neutral-500">{effectLabel(e)}</span>
                </button>
              ))}
            </div>
            <div className="my-2 h-px bg-neutral-100" />
            <button type="button" aria-pressed={state.spoiler} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().toggleSpoiler().run()} className={cn(ITEM, state.spoiler && 'bg-neutral-100')}>
              <EyeSlash size={16} className="text-neutral-500" />
              <span className="flex-1">
                <span className="block font-medium text-neutral-800">{t('editor.blocks_v2.spoiler', 'Spoiler')}</span>
                <span className="block text-[11px] text-neutral-400">{t('editor.blocks_v2.spoiler_hint', 'Blurred until learners click it')}</span>
              </span>
              {state.spoiler && <Check size={13} />}
            </button>
            <button type="button" aria-pressed={state.kbd} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().toggleKbd().run()} className={cn(ITEM, state.kbd && 'bg-neutral-100')}>
              <Keyboard size={16} className="text-neutral-500" />
              <span className="flex-1 font-medium text-neutral-800">{t('editor.blocks_v2.kbd', 'Keyboard key')}</span>
              {state.kbd && <Check size={13} />}
            </button>
            <div className="mt-1 rounded-lg p-2 ring-1 ring-inset ring-neutral-200">
              <div className="mb-1.5 flex items-center gap-2 text-[12px] font-medium text-neutral-700">
                <BookOpenText size={15} className="text-neutral-500" />
                {t('editor.blocks_v2.definition', 'Definition')}
                <span className="text-[11px] font-normal text-neutral-400">{t('editor.blocks_v2.definition_hint', 'shown on hover or tap')}</span>
              </div>
              <form
                className="flex items-center gap-1"
                onSubmit={(e) => {
                  e.preventDefault()
                  if (noteDraft.trim()) chain().setDefinition(noteDraft.trim()).run()
                  else chain().unsetDefinition().run()
                  setPanel(null)
                }}
              >
                <input
                  value={noteDraft}
                  onChange={(e) => setNoteDraft(e.target.value)}
                  maxLength={500}
                  placeholder={t('editor.blocks_v2.definition_placeholder', 'What does this term mean?')}
                  aria-label={t('editor.blocks_v2.definition', 'Definition')}
                  className="h-8 min-w-0 flex-1 rounded-lg bg-neutral-100/80 px-2.5 text-[13px] outline-none placeholder:text-neutral-400 focus:bg-neutral-100"
                />
                <button type="submit" className={buttonClass('secondary', 'sm')}>{t('editor.blocks.common.apply', 'Apply')}</button>
              </form>
            </div>
          </div>
        )}

        {selectionAI.panel}

        {panel === 'more' && (
          <div role="menu" className={cn(PANEL, 'end-0 w-[240px]')}>
            <div className="px-2 pb-1.5 pt-1 text-[11px] tabular-nums text-neutral-400">
              {t('editor.blocks_v2.word_count', '{{count}} words · {{chars}} characters', { count: words.words, chars: words.chars })}
            </div>
            <button type="button" role="menuitem" aria-pressed={state.sup} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().toggleSuperscript().run()} className={cn(ITEM, state.sup && 'bg-neutral-100')}><TextSuperscript size={16} className="text-neutral-500" /><span className="flex-1">{t('editor.blocks_v2.superscript', 'Superscript')}</span><kbd className="text-[10px] text-neutral-400">{MOD}.</kbd></button>
            <button type="button" role="menuitem" aria-pressed={state.sub} onMouseDown={(e) => e.preventDefault()} onClick={() => chain().toggleSubscript().run()} className={cn(ITEM, state.sub && 'bg-neutral-100')}><TextSubscript size={16} className="text-neutral-500" /><span className="flex-1">{t('editor.blocks_v2.subscript', 'Subscript')}</span><kbd className="text-[10px] text-neutral-400">{MOD},</kbd></button>
            <button type="button" role="menuitem" onMouseDown={(e) => e.preventDefault()} onClick={() => { chain().unsetAllMarks().run(); setPanel(null) }} className={ITEM}><TextAa size={16} className="text-neutral-500" /><span className="flex-1">{t('editor.blocks_v2.clear_formatting', 'Clear formatting')}</span></button>
            <div className="my-1 h-px bg-neutral-100" />
            <button type="button" role="menuitem" onMouseDown={(e) => e.preventDefault()} onClick={() => { navigator.clipboard?.writeText(state.text).then(() => toast.success(t('editor.blocks_v2.copied', 'Copied'))).catch(() => {}); setPanel(null) }} className={ITEM}><Copy size={16} className="text-neutral-500" /><span className="flex-1">{t('editor.blocks_v2.copy_text', 'Copy text')}</span></button>
            <button type="button" role="menuitem" onMouseDown={(e) => e.preventDefault()} onClick={() => { navigator.clipboard?.writeText(passageLink(learnerUrl(), state.text)).then(() => toast.success(t('editor.blocks_v2.link_copied', 'Link to this passage copied'))).catch(() => {}); setPanel(null) }} className={ITEM}><LinkIcon size={16} className="text-neutral-500" /><span className="flex-1">{t('editor.blocks_v2.copy_passage_link', 'Copy link to this passage')}</span></button>
            <button type="button" role="menuitem" onMouseDown={(e) => e.preventDefault()} onClick={() => { window.open(`/search?q=${encodeURIComponent(state.text.trim().slice(0, 120))}`, '_blank', 'noopener,noreferrer'); setPanel(null) }} className={ITEM}><MagnifyingGlass size={16} className="text-neutral-500" /><span className="flex-1">{t('editor.blocks_v2.search_selection', 'Search the library for this')}</span></button>
          </div>
        )}
      </div>
    </BubbleMenu>
  )
}
