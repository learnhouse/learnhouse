import { DividerVerticalIcon } from '@radix-ui/react-icons'
import {
  ArrowCounterClockwise,
  ArrowClockwise,
  Books,
  BracketsCurly,
  CaretDown,
  CheckCircle,
  Code,
  Columns,
  ColumnsPlusRight,
  Cube,
  CursorClick,
  FileText,
  Hash,
  Globe,
  Headphones,
  Image as ImageIcon,
  Info,
  Lightbulb,
  Link,
  ListBullets,
  ListNumbers,
  Minus,
  PuzzlePiece,
  Rows,
  RowsPlusBottom,
  SealQuestion,
  Sigma,
  Sparkle,
  SquaresFour,
  Layout,
  FloppyDiskBack,
  Table,
  Tag,
  TextB,
  TextItalic,
  TextStrikethrough,
  User,
  UsersThree,
  VideoCamera,
  Warning,
  XCircle,
} from '@phosphor-icons/react'
import { SiYoutube } from '@icons-pack/react-simple-icons'
import ToolTip from '@components/Objects/StyledElements/Tooltip/Tooltip'
import { EDITOR_EVENTS, emitEditorEvent } from '../Templates/templateContent'
import React from 'react'
import Image from 'next/image'
import LinkInputTooltip from './LinkInputTooltip'
import lrnaiIcon from 'public/lrnai_icon.png'
import { useOrg } from '@components/Contexts/OrgContext'
import { useTranslation } from 'react-i18next'
import dynamic from 'next/dynamic'
import { useDynamicLookups } from '../Extensions/Dynamic/useDynamicLookups'
import { useTaggableCommunities } from '@components/Objects/Communities/Tags/communityTags'
import * as PopoverPrimitive from '@radix-ui/react-popover'

const ExperiencesGallery = dynamic(() => import('../Extensions/Experiences/ExperiencesGallery'), { ssr: false })

// The Experiences button: a gallery of the interactive blocks (Scenarios,
// Flashcards, Sort it, Sequence…). Picking one inserts it, filled in.
function ExperiencesButton({ editor, open, onOpenChange }: { editor: any; open: boolean; onOpenChange: (_open: boolean) => void }) {
  const { t } = useTranslation()
  const label = t('editor.experiences.toolbar_label')
  return (
    <PopoverPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <ToolTip content={label}>
        <PopoverPrimitive.Trigger asChild>
          <button
            type="button"
            aria-label={label}
            aria-haspopup="dialog"
            // Keep the editor selection so the block lands where the cursor was.
            onMouseDown={(e) => e.preventDefault()}
            className={`editor-tool-btn editor-tool-btn-interactive shrink-0 gap-1 ${open ? 'is-active' : ''}`}
          >
            <Sparkle size={15} weight="fill" />
            <span className="hidden text-xs font-medium lg:inline">{label}</span>
          </button>
        </PopoverPrimitive.Trigger>
      </ToolTip>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align="start"
          sideOffset={8}
          collisionPadding={12}
          style={{ zIndex: 'var(--z-popover)' }}
          className="w-[560px] max-w-[calc(100vw-24px)] rounded-2xl bg-white p-3 shadow-[0_12px_32px_rgba(0,0,0,0.10),0_0_0_1px_rgba(0,0,0,0.08)] outline-none data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95"
          onOpenAutoFocus={(e) => {
            const first = (e.currentTarget as HTMLElement)?.querySelector<HTMLElement>('[data-exp-card]')
            if (first) {
              e.preventDefault()
              first.focus()
            }
          }}
        >
          <ExperiencesGallery editor={editor} onInserted={() => onOpenChange(false)} />
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  )
}

const VariablePicker = dynamic(() => import('../Extensions/Dynamic/VariablePicker'), { ssr: false })
const CustomVariablesModal = dynamic(() => import('../Extensions/Dynamic/CustomVariablesModal'), { ssr: false })

type ToolbarMenuItem = {
  key: string
  label: string
  icon: React.ReactNode
  color?: string
  variant?: string
  active?: boolean
  /** Section heading shown above the first item of each section. */
  section?: string
  onSelect: () => void
}

type ToolbarMenuProps = {
  id: string
  openMenu: string | null
  setOpenMenu: React.Dispatch<React.SetStateAction<string | null>>
  label: string
  icon: React.ReactNode
  variant?: string
  active?: boolean
  items: ToolbarMenuItem[]
  children?: React.ReactNode
}

// A toolbar button that opens a dropdown of actions. Only one menu is open at a
// time (the parent owns `openMenu`), and clicking outside or pressing Escape closes it.
function ToolbarMenu({ id, openMenu, setOpenMenu, label, icon, variant = '', active, items, children }: ToolbarMenuProps) {
  const ref = React.useRef<HTMLDivElement>(null)
  const isOpen = openMenu === id

  React.useEffect(() => {
    if (!isOpen) return
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpenMenu(null)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenMenu(null)
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [isOpen, setOpenMenu])

  return (
    <div ref={ref} className="relative inline-block shrink-0">
      <ToolTip content={label}>
        <div
          role="button"
          tabIndex={0}
          aria-label={label}
          aria-haspopup="menu"
          aria-expanded={isOpen}
          // Keep the editor selection so inserts land where the cursor was.
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setOpenMenu(isOpen ? null : id)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown') {
              e.preventDefault()
              setOpenMenu(id)
              // Keyboard users land on the first item
              requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>('[role=menuitem]')?.focus())
            }
          }}
          className={`editor-tool-btn ${variant} ${isOpen || active ? 'is-active' : ''}`}
        >
          {icon}
          <CaretDown size={10} />
        </div>
      </ToolTip>
      {isOpen && (
        <div
          className="editor-menu-dropdown"
          role="menu"
          aria-label={label}
          onKeyDown={(e) => {
            if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
            e.preventDefault()
            const list = [...(ref.current?.querySelectorAll<HTMLElement>('[role=menuitem]') ?? [])]
            const at = list.indexOf(document.activeElement as HTMLElement)
            list[(at + (e.key === 'ArrowDown' ? 1 : list.length - 1)) % list.length]?.focus()
          }}
        >
          {items.map((item, index) => (
            <React.Fragment key={item.key}>
            {item.section && item.section !== items[index - 1]?.section && (
              <div role="presentation" className="px-2 pb-0.5 pt-1.5 text-[10px] font-semibold uppercase tracking-wide text-neutral-400">
                {item.section}
              </div>
            )}
            <div
              role="menuitem"
              tabIndex={-1}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                setOpenMenu(null)
                item.onSelect()
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  setOpenMenu(null)
                  item.onSelect()
                }
              }}
              className={`editor-menu-item ${item.active ? 'is-active' : ''}`}
            >
              <span className="icon">
                <span className={`flex ${item.color ?? ''}`}>{item.icon}</span>
              </span>
              <span className="label">{item.label}</span>
            </div>
            </React.Fragment>
          ))}
        </div>
      )}
      {children}
    </div>
  )
}

type ToolbarButtonProps = Omit<ToolbarMenuItem, 'key'>

function ToolbarButton({ label, icon, variant = '', active, onSelect }: ToolbarButtonProps) {
  return (
    <ToolTip content={label}>
      <button
        type="button"
        aria-label={label}
        aria-pressed={active === undefined ? undefined : !!active}
        onMouseDown={(e) => e.preventDefault()}
        onClick={onSelect}
        className={`editor-tool-btn ${variant} ${active ? 'is-active' : ''}`}
      >
        {icon}
      </button>
    </ToolTip>
  )
}

export const ToolbarButtons = React.memo(({ editor }: any) => {
  const { t } = useTranslation()
  const [openMenu, setOpenMenu] = React.useState<string | null>(null)
  const [showLinkInput, setShowLinkInput] = React.useState(false)
  const [showVariables, setShowVariables] = React.useState(false)
  const [showCustomVariables, setShowCustomVariables] = React.useState(false)
  const lookups = useDynamicLookups()
  const communities = useTaggableCommunities()
  React.useEffect(() => {
    if (editor?.storage?.communityTagSuggestion) editor.storage.communityTagSuggestion.communities = communities
  }, [editor, communities])

  // The {{ autocomplete reads the org's custom variables from here.
  React.useEffect(() => {
    if (editor?.storage?.variableSuggestion) editor.storage.variableSuggestion.custom = lookups.customDefs
  }, [editor, lookups.customDefs])

  const insertVariable = (path: string) => {
    editor.chain().focus().insertDynamicVariable(path).run()
    setShowVariables(false)
    setShowCustomVariables(false)
  }
  const linkButtonRef = React.useRef<HTMLButtonElement>(null)

  // Get AI feature from resolved_features
  const orgContext = useOrg() as any
  const rf = orgContext?.config?.config?.resolved_features
  const canUseAI = rf?.ai?.enabled === true

  if (!editor) {
    return null
  }

  const insertBlock = (content: any) => () => editor.chain().focus().insertContent(content).run()

  const listItems: ToolbarMenuItem[] = [
    {
      key: 'bullet',
      label: t('editor.toolbar.bullet_list'),
      icon: <ListBullets size={15} />,
      active: editor.isActive('bulletList'),
      onSelect: () => {
        if (editor.isActive('bulletList')) {
          editor.chain().focus().toggleBulletList().run()
        } else {
          editor.chain().focus().toggleOrderedList().run()
          editor.chain().focus().toggleBulletList().run()
        }
      }
    },
    {
      key: 'ordered',
      label: t('editor.toolbar.ordered_list'),
      icon: <ListNumbers size={15} />,
      active: editor.isActive('orderedList'),
      onSelect: () => {
        if (editor.isActive('orderedList')) {
          editor.chain().focus().toggleOrderedList().run()
        } else {
          editor.chain().focus().toggleBulletList().run()
          editor.chain().focus().toggleOrderedList().run()
        }
      }
    }
  ]

  const tableItems: ToolbarMenuItem[] = [
    {
      key: 'insert',
      label: t('editor.toolbar.insert_table'),
      icon: <Table size={15} />,
      onSelect: () => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
    },
    {
      key: 'add_row',
      label: t('editor.toolbar.add_row'),
      icon: <RowsPlusBottom size={15} />,
      onSelect: () => editor.chain().focus().addRowAfter().run()
    },
    {
      key: 'add_column',
      label: t('editor.toolbar.add_column'),
      icon: <ColumnsPlusRight size={15} />,
      onSelect: () => editor.chain().focus().addColumnAfter().run()
    },
    {
      key: 'delete_row',
      label: t('editor.toolbar.delete_row'),
      icon: <Rows size={15} />,
      onSelect: () => editor.chain().focus().deleteRow().run()
    },
    {
      key: 'delete_column',
      label: t('editor.toolbar.delete_column'),
      icon: <Columns size={15} />,
      onSelect: () => editor.chain().focus().deleteColumn().run()
    }
  ]

  const calloutItems: ToolbarMenuItem[] = [
    { type: 'info',    label: t('editor.blocks.callout_block.type_info'),    icon: <Info size={14} weight="fill" />,        color: 'text-gray-500'   },
    { type: 'warning', label: t('editor.blocks.callout_block.type_warning'), icon: <Warning size={14} weight="fill" />,     color: 'text-yellow-500' },
    { type: 'tip',     label: t('editor.blocks.callout_block.type_tip'),     icon: <Lightbulb size={14} weight="fill" />,   color: 'text-green-500'  },
    { type: 'success', label: t('editor.blocks.callout_block.type_success'), icon: <CheckCircle size={14} weight="fill" />, color: 'text-teal-500'   },
    { type: 'error',   label: t('editor.blocks.callout_block.type_error'),   icon: <XCircle size={14} weight="fill" />,     color: 'text-red-500'    },
  ].map(({ type, ...item }) => ({
    ...item,
    key: type,
    onSelect: insertBlock({ type: 'callout', attrs: { type }, content: [{ type: 'paragraph' }] }),
  }))

  // Shown as their own buttons so the range of blocks stays visible.
  const mediaButtons: ToolbarMenuItem[] = [
    {
      key: 'image',
      label: t('editor.blocks.image'),
      icon: <ImageIcon size={15} weight="fill" />,
      variant: 'editor-tool-btn-media',
      onSelect: insertBlock({ type: 'blockImage' })
    },
    {
      key: 'video',
      label: t('editor.blocks.video'),
      icon: <VideoCamera size={15} weight="fill" />,
      variant: 'editor-tool-btn-media',
      onSelect: insertBlock({ type: 'blockVideo' })
    },
    {
      key: 'audio',
      label: t('editor.blocks.audio'),
      icon: <Headphones size={15} weight="fill" />,
      variant: 'editor-tool-btn-media',
      onSelect: insertBlock({ type: 'blockAudio' })
    },
    {
      key: 'pdf',
      label: t('editor.blocks.pdf'),
      icon: <FileText size={15} weight="fill" />,
      variant: 'editor-tool-btn-document',
      onSelect: insertBlock({ type: 'blockPDF' })
    },
    {
      key: 'library',
      label: t('editor.blocks.library'),
      icon: <Books size={15} weight="fill" />,
      variant: 'editor-tool-btn-document',
      onSelect: insertBlock({ type: 'blockLibrary' })
    }
  ]

  const embedItems: ToolbarMenuItem[] = [
    {
      key: 'embed',
      label: t('editor.blocks.embed'),
      icon: <Cube size={15} weight="fill" />,
      color: 'text-teal-600',
      onSelect: insertBlock({ type: 'blockEmbed' })
    },
    {
      // Same block as Embed, listed so YouTube is easy to find.
      key: 'youtube',
      label: t('editor.blocks.youtube'),
      icon: <SiYoutube size={15} />,
      color: 'text-red-600',
      onSelect: insertBlock({ type: 'blockEmbed' })
    },
    {
      key: 'web_preview',
      label: t('editor.blocks.web_preview'),
      icon: <Globe size={15} weight="fill" />,
      color: 'text-sky-600',
      onSelect: insertBlock({ type: 'blockWebPreview' })
    }
  ]

  const mathButton: ToolbarButtonProps = {
    label: t('editor.blocks.math'),
    icon: <Sigma size={15} weight="fill" />,
    variant: 'editor-tool-btn-math',
    onSelect: insertBlock({ type: 'blockMathEquation' })
  }

  const codeItems: ToolbarMenuItem[] = [
    {
      key: 'code',
      label: t('editor.toolbar.code_block'),
      icon: <Code size={15} weight="fill" />,
      active: editor.isActive('codeBlock'),
      onSelect: () => editor.chain().focus().toggleCodeBlock().run()
    },
    {
      key: 'playground',
      label: t('editor.toolbar.code_playground'),
      icon: <BracketsCurly size={15} weight="fill" />,
      onSelect: insertBlock({
        type: 'blockCode',
        attrs: {
          mode: 'advanced',
          languageId: 71,
          languageName: 'Python 3',
          starterCode: '# Write your code here\n',
          testCases: [],
        },
      })
    }
  ]

  const interactiveButtons: ToolbarMenuItem[] = [
    {
      key: 'quiz',
      label: t('editor.blocks.quiz'),
      icon: <SealQuestion size={15} weight="fill" />,
      variant: 'editor-tool-btn-interactive',
      onSelect: insertBlock({ type: 'blockQuiz' })
    },
    {
      key: 'h5p',
      label: t('editor.blocks.h5p'),
      icon: <PuzzlePiece size={15} weight="fill" />,
      variant: 'editor-tool-btn-interactive',
      onSelect: insertBlock({ type: 'blockH5P' })
    }
  ]

  const elementItems: ToolbarMenuItem[] = [
    {
      key: 'divider',
      label: t('editor.blocks.divider'),
      icon: <Minus size={15} weight="bold" />,
      color: 'text-slate-600',
      onSelect: () => editor.chain().focus().setHorizontalRule().run()
    },
    {
      key: 'badge',
      label: t('editor.blocks.badge'),
      icon: <Tag size={15} weight="fill" />,
      color: 'text-pink-600',
      onSelect: insertBlock({ type: 'badge', content: [{ type: 'text', text: 'Badge' }] })
    },
    {
      key: 'button',
      label: t('editor.blocks.button'),
      icon: <CursorClick size={15} weight="fill" />,
      color: 'text-green-600',
      onSelect: insertBlock({ type: 'button', content: [{ type: 'text', text: 'Button' }] })
    },
    {
      key: 'user',
      label: t('editor.blocks.user'),
      icon: <User size={15} weight="fill" />,
      color: 'text-indigo-600',
      onSelect: insertBlock({ type: 'blockUser' })
    }
  ]
  // The {} menu holds templates and variables (it replaced the header's
  // Templates button). The Templates modal itself is owned by Editor.tsx.
  const templatesSection = t('editor.toolbar.templates_section', 'Templates')
  const variablesSection = t('editor.toolbar.variables_section', 'Variables')
  const dynamicItems: ToolbarMenuItem[] = [
    {
      key: 'templates-insert',
      section: templatesSection,
      label: t('editor.toolbar.templates_insert', 'Insert a template…'),
      icon: <Layout size={15} weight="bold" />,
      color: 'text-fuchsia-700',
      onSelect: () => emitEditorEvent(EDITOR_EVENTS.openTemplates),
    },
    {
      key: 'templates-save',
      section: templatesSection,
      label: t('editor.toolbar.templates_save', 'Save this page as a template…'),
      icon: <FloppyDiskBack size={15} weight="bold" />,
      color: 'text-fuchsia-700',
      onSelect: () => emitEditorEvent(EDITOR_EVENTS.saveTemplate),
    },
    {
      key: 'variable',
      section: variablesSection,
      label: t('editor.dynamic.toolbar.variable', { example: '{{', defaultValue: 'Insert a variable (or type {{example}})' }),
      icon: <BracketsCurly size={15} weight="bold" />,
      color: 'text-fuchsia-700',
      onSelect: () => setShowVariables(true)
    },
    {
      key: 'conditional',
      section: variablesSection,
      label: t('editor.dynamic.toolbar.conditional', 'Content only some learners see'),
      icon: <UsersThree size={15} weight="fill" />,
      color: 'text-fuchsia-700',
      onSelect: () => editor.chain().focus().insertConditionalBlock({ openRules: true }).run()
    },
    {
      key: 'community',
      section: variablesSection,
      label: t('editor.dynamic.toolbar.community', { example: '#', defaultValue: 'Link a community (or type {{example}})' }),
      icon: <Hash size={15} weight="bold" />,
      color: 'text-fuchsia-700',
      onSelect: () => editor.chain().focus().insertContent(' #').run()
    }
  ]

  const handleLinkClick = () => {
    // Store the current selection
    const { from, to } = editor.state.selection

    setShowLinkInput(true)

    // Restore the selection after a small delay to ensure the tooltip is rendered
    setTimeout(() => {
      editor.commands.setTextSelection({ from, to })
    }, 0)
  }

  const getCurrentLinkUrl = () => {
    if (editor.isActive('link')) {
      return editor.getAttributes('link').href
    }
    return ''
  }

  const handleLinkSave = (url: string) => {
    editor
      .chain()
      .focus()
      .setLink({
        href: url,
        target: '_blank',
        rel: 'noopener noreferrer'
      })
      .run()
    setShowLinkInput(false)
  }

  const handleLinkCancel = () => {
    setShowLinkInput(false)
  }

  return (
    <div className="editor-toolbar-row flex flex-row items-center justify-start flex-nowrap md:flex-wrap overflow-x-auto md:overflow-visible scrollbar-hide gap-[7px] max-[1200px]:gap-[5px]">
      {/* Real buttons: reachable with Tab, operable with Enter/Space, toggles announce their state. */}
      <button type="button" className="editor-tool-btn" onClick={() => editor.chain().focus().undo().run()} aria-label={t('editor.toolbar.undo')}>
        <ArrowCounterClockwise size={15} aria-hidden="true" />
      </button>
      <button type="button" className="editor-tool-btn" onClick={() => editor.chain().focus().redo().run()} aria-label={t('editor.toolbar.redo')}>
        <ArrowClockwise size={15} aria-hidden="true" />
      </button>
      <button
        type="button"
        onClick={() => editor.chain().focus().toggleBold().run()}
        className={`editor-tool-btn ${editor.isActive('bold') ? 'is-active' : ''}`}
        aria-label={t('editor.toolbar.bold')}
        aria-pressed={editor.isActive('bold')}
      >
        <TextB size={15} aria-hidden="true" />
      </button>
      <button
        type="button"
        onClick={() => editor.chain().focus().toggleItalic().run()}
        className={`editor-tool-btn ${editor.isActive('italic') ? 'is-active' : ''}`}
        aria-label={t('editor.toolbar.italic')}
        aria-pressed={editor.isActive('italic')}
      >
        <TextItalic size={15} aria-hidden="true" />
      </button>
      <button
        type="button"
        onClick={() => editor.chain().focus().toggleStrike().run()}
        className={`editor-tool-btn ${editor.isActive('strike') ? 'is-active' : ''}`}
        aria-label={t('editor.toolbar.strikethrough')}
        aria-pressed={editor.isActive('strike')}
      >
        <TextStrikethrough size={15} aria-hidden="true" />
      </button>
      <ToolTip content={t('editor.toolbar.link')}>
        <div style={{ position: 'relative' }}>
          <button
            type="button"
            ref={linkButtonRef}
            onClick={handleLinkClick}
            className={`editor-tool-btn editor-tool-btn-link ${editor.isActive('link') ? 'is-active' : ''}`}
            aria-label={t('editor.toolbar.link')}
            aria-pressed={editor.isActive('link')}
          >
            <Link size={15} aria-hidden="true" />
          </button>
          {showLinkInput && (
            <LinkInputTooltip
              onSave={handleLinkSave}
              onCancel={handleLinkCancel}
              currentUrl={getCurrentLinkUrl()}
            />
          )}
        </div>
      </ToolTip>
      <select
        className="editor-tool-select"
        aria-label={t('accessibility.text_style')}
        value={
          editor.isActive('heading', { level: 1 }) ? "1" :
          editor.isActive('heading', { level: 2 }) ? "2" :
          editor.isActive('heading', { level: 3 }) ? "3" :
          editor.isActive('heading', { level: 4 }) ? "4" :
          editor.isActive('heading', { level: 5 }) ? "5" :
          editor.isActive('heading', { level: 6 }) ? "6" : "0"
        }
        onChange={(e) => {
          const value = e.target.value;
          if (value === "0") {
            editor.chain().focus().setParagraph().run();
          } else {
            editor.chain().focus().toggleHeading({ level: parseInt(value) }).run();
          }
        }}
      >
        <option value="0">{t('editor.toolbar.paragraph')}</option>
        <option value="1">{t('editor.toolbar.heading1')}</option>
        <option value="2">{t('editor.toolbar.heading2')}</option>
        <option value="3">{t('editor.toolbar.heading3')}</option>
        <option value="4">{t('editor.toolbar.heading4')}</option>
        <option value="5">{t('editor.toolbar.heading5')}</option>
        <option value="6">{t('editor.toolbar.heading6')}</option>
      </select>
      <ToolbarMenu
        id="list"
        openMenu={openMenu}
        setOpenMenu={setOpenMenu}
        label={t('editor.toolbar.list')}
        icon={<ListBullets size={15} />}
        active={editor.isActive('bulletList') || editor.isActive('orderedList')}
        items={listItems}
      />
      <ToolbarMenu
        id="table"
        openMenu={openMenu}
        setOpenMenu={setOpenMenu}
        label={t('editor.toolbar.table')}
        icon={<Table size={15} />}
        items={tableItems}
      />
      <DividerVerticalIcon aria-hidden="true"
        style={{ marginTop: 'auto', marginBottom: 'auto', color: 'grey' }}
      />
      <ToolbarMenu
        id="callout"
        openMenu={openMenu}
        setOpenMenu={setOpenMenu}
        label={t('editor.blocks.callout')}
        icon={<Info size={15} />}
        variant="editor-tool-btn-info"
        active={editor.isActive('callout') || editor.isActive('calloutInfo') || editor.isActive('calloutWarning')}
        items={calloutItems}
      />
      {mediaButtons.map(({ key, ...item }) => <ToolbarButton key={key} {...item} />)}
      <ToolbarMenu
        id="embed"
        openMenu={openMenu}
        setOpenMenu={setOpenMenu}
        label={t('editor.blocks.embed')}
        icon={<Cube size={15} weight="fill" />}
        variant="editor-tool-btn-embed"
        items={embedItems}
      />
      <ToolbarButton {...mathButton} />
      <ToolbarMenu
        id="code"
        openMenu={openMenu}
        setOpenMenu={setOpenMenu}
        label={t('editor.toolbar.code_block')}
        icon={<Code size={15} weight="fill" />}
        variant="editor-tool-btn-code"
        active={editor.isActive('codeBlock') || editor.isActive('blockCode')}
        items={codeItems}
      />
      {interactiveButtons.map(({ key, ...item }) => <ToolbarButton key={key} {...item} />)}
      <ExperiencesButton editor={editor} open={openMenu === 'experiences'} onOpenChange={(o) => setOpenMenu(o ? 'experiences' : null)} />
      <ToolbarMenu
        id="elements"
        openMenu={openMenu}
        setOpenMenu={setOpenMenu}
        label={t('editor.toolbar.elements_menu')}
        icon={<SquaresFour size={15} weight="fill" />}
        variant="editor-tool-btn-badge"
        items={elementItems}
      />
      <DividerVerticalIcon aria-hidden="true" style={{ marginTop: 'auto', marginBottom: 'auto', color: 'grey', opacity: 0.5 }} />
      <ToolbarMenu
        id="dynamic"
        openMenu={openMenu}
        setOpenMenu={setOpenMenu}
        label={t('editor.toolbar.templates_variables', 'Templates & variables')}
        icon={<BracketsCurly size={15} weight="bold" />}
        variant="editor-tool-btn-dynamic"
        active={showVariables}
        items={dynamicItems}
      >
        {showVariables && (
          <VariablePicker
            customDefs={lookups.customDefs}
            onPick={(def) => insertVariable(def.path)}
            onManageCustom={() => {
              setShowVariables(false)
              setShowCustomVariables(true)
            }}
            onClose={() => setShowVariables(false)}
          />
        )}
      </ToolbarMenu>
      {showCustomVariables && (
        <CustomVariablesModal onClose={() => setShowCustomVariables(false)} onInsert={insertVariable} />
      )}
      <ToolTip content={canUseAI ? t('editor.blocks.magic_block') : t('editor.blocks.magic_block_disabled')}>
        {canUseAI ? (
          <div
            className="editor-tool-btn editor-tool-btn-magic"
            onClick={() =>
              editor.chain().focus().insertContent({
                type: 'blockMagic',
              }).run()
            }
            aria-label={t('editor.blocks.magic_block')}
          >
            <Image src={lrnaiIcon} alt={t('editor.blocks.magic_block_content.title')} width={15} height={15} />
          </div>
        ) : (
          <div className="editor-tool-btn editor-tool-btn-magic editor-tool-btn-magic-disabled" aria-label={t('editor.blocks.magic_block_disabled')}>
            <Image src={lrnaiIcon} alt={t('editor.blocks.magic_block_content.title')} width={15} height={15} />
          </div>
        )}
      </ToolTip>
    </div>
  )
})

ToolbarButtons.displayName = 'ToolbarButtons'
