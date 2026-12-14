/*
 The rules behind the editor's accessibility check: one walk over the page,
 one list of issues. Pure (no React, no DOM), so the panel, the fixes and the
 tests share it. The server has a smaller set for whole courses
 (services/ai/tools/course_quality.py, `_a11y`); keep shared rules in step.
*/
import type { Node as PMNode } from '@tiptap/pm/model'

export type IssueSeverity = 'error' | 'warning' | 'review'

/** Every rule with its severity, in the order the panel lists them. */
export const RULES = {
  image_no_alt: 'error',
  activity_image_no_title: 'error',
  audio_no_transcript: 'error',
  table_no_header: 'error',
  button_no_text: 'error',
  low_contrast: 'error',
  alt_weak: 'warning',
  vague_link: 'warning',
  link_url: 'warning',
  heading_h1: 'warning',
  heading_skip: 'warning',
  heading_empty: 'warning',
  fake_heading: 'warning',
  embed_no_title: 'warning',
  chart_no_title: 'warning',
  video_captions: 'review',
  pdf_review: 'review',
} as const satisfies Record<string, IssueSeverity>

export type IssueCode = keyof typeof RULES

export interface A11yIssue {
  /** Same for the same problem at the same place, so a fix can find it again. */
  id: string
  code: IssueCode
  severity: IssueSeverity
  /** The block to show, or the first character for problems in running text. */
  pos: number
  /** End of the text concerned (links, colours, button labels). */
  to?: number
  /** What the author recognises it by: a caption, a file name, the text itself. */
  snippet: string
  /** Where a typed answer goes: a node attribute, or an entry inside one. */
  field?: { attr: string; index?: number; key?: string }
  /** The current value of that field, to start from. */
  value?: string
  /** Heading level the fix would give. */
  level?: number
  /** The text style the contrast fix removes. */
  mark?: 'textColor' | 'textEffect'
  /** Review items: what the author vouches for. A new file asks again. */
  source?: string
}

// ─── Text ────────────────────────────────────────────────────────────────

/** Link texts that say nothing out of context, in the languages of the app. */
const VAGUE = new Set(
  [
    'click here|click|here|this|link|this link|read more|more|learn more|see more|go|details|open',
    'cliquez ici|ici|lien|ce lien|en savoir plus|lire la suite|plus|voir plus',
    'haz clic aquí|clic aquí|aquí|enlace|este enlace|leer más|más|ver más|más información',
    'clique aqui|aqui|este link|leia mais|mais|saiba mais|ver mais',
    'hier klicken|klicken sie hier|hier|mehr|mehr lesen|weiterlesen|mehr erfahren',
    'clicca qui|qui|questo link|leggi di più|di più|scopri di più',
    'klik hier|deze link|lees meer|meer|meer informatie',
    'kliknij tutaj|tutaj|tu|czytaj więcej|więcej|dowiedz się więcej',
    'kliknite sem|sem|tu|čítať viac|viac|zistiť viac',
    'нажмите здесь|здесь|тут|ссылка|подробнее|читать далее|ещё',
    'натисніть тут|тут|посилання|детальніше|читати далі|більше',
    'buraya tıklayın|tıklayın|buraya|bağlantı|devamı|daha fazla|devamını oku',
    'اضغط هنا|انقر هنا|هنا|رابط|هذا الرابط|اقرأ المزيد|المزيد',
    'اینجا کلیک کنید|اینجا|پیوند|لینک|بیشتر|ادامه مطلب',
    'यहाँ क्लिक करें|यहां क्लिक करें|यहाँ|यहां|लिंक|और पढ़ें|अधिक',
    'এখানে ক্লিক করুন|এখানে|লিংক|আরও পড়ুন|আরও',
    'klik di sini|di sini|tautan|baca selengkapnya|selengkapnya',
    'nhấp vào đây|bấm vào đây|tại đây|đây|liên kết|đọc thêm|xem thêm',
    'คลิกที่นี่|ที่นี่|ลิงก์|อ่านเพิ่มเติม|เพิ่มเติม',
    '点击这里|点击此处|这里|此处|链接|更多|阅读更多|了解更多',
    'こちら|ここ|ここをクリック|こちらをクリック|リンク|詳細|もっと見る|続きを読む',
    '여기|여기를 클릭|여기를 클릭하세요|링크|더 보기|더보기|자세히',
  ].flatMap((line) => line.split('|').map((s) => bare(s)))
)

/** Letters and digits only, lower case, single spaces. */
function bare(text: string): string {
  return text
    .normalize('NFC')
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}\s]/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

export const isVagueText = (text: string): boolean => {
  const b = bare(text)
  return !b || VAGUE.has(b)
}

/** A long address as link text: a screen reader spells it out. */
export const isUrlText = (text: string): boolean => /^(https?:\/\/|www\.)\S+$/i.test(text.trim()) && text.trim().length > 30

/** Alt text that is a file name or just says it is a picture. */
export function isWeakAlt(alt: string): boolean {
  const v = alt.trim()
  if (/^\S*\.(jpe?g|png|gif|webp|svg|avif|heic|bmp|tiff?)$/i.test(v)) return true
  return /^(img|image|dsc|dscn|screen ?shot|photo|picture|pic|untitled)[\s_-]*\d*$/i.test(v)
}

// ─── Contrast ────────────────────────────────────────────────────────────

/** The colours of blocks.css (a test keeps the two in step). */
export const TEXT_HEX: Record<string, string> = {
  gray: '#737373',
  red: '#dc2626',
  orange: '#c2410c',
  amber: '#b45309',
  green: '#15803d',
  teal: '#0f766e',
  blue: '#2563eb',
  purple: '#7c3aed',
  pink: '#db2777',
}
export const FILL_HEX: Record<string, string> = {
  gray: '#f1f1f1',
  red: '#fee2e2',
  orange: '#ffedd5',
  amber: '#fef3c7',
  green: '#dcfce7',
  teal: '#ccfbf1',
  blue: '#dbeafe',
  purple: '#ede9fe',
  pink: '#fce7f3',
}
export const MARKER_HEX: Record<string, string> = {
  gray: '#d4d4d4',
  red: '#fca5a5',
  orange: '#fdba74',
  amber: '#fcd34d',
  green: '#86efac',
  teal: '#5eead4',
  blue: '#93c5fd',
  purple: '#c4b5fd',
  pink: '#f9a8d4',
}
export const GRADIENT_HEX: Record<string, string[]> = {
  'gradient-sunset': ['#f97316', '#e11d48', '#9333ea'],
  'gradient-ocean': ['#0284c7', '#0d9488', '#16a34a'],
  'gradient-aurora': ['#2563eb', '#7c3aed', '#db2777'],
}

const luminance = (hex: string): number => {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** WCAG contrast ratio of two #rrggbb colours. */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

/** The style that makes this text hard to read, or null when it is fine. */
function faintStyle(node: PMNode, minimum: number): 'textColor' | 'textEffect' | null {
  const attrs = (name: string) => node.marks.find((m) => m.type.name === name)?.attrs
  const gradient = GRADIENT_HEX[attrs('textEffect')?.effect]
  if (gradient) return gradient.some((hex) => contrast(hex, '#ffffff') < minimum) ? 'textEffect' : null
  const ink = TEXT_HEX[attrs('textColor')?.color]
  if (!ink) return null
  const highlight = attrs('highlight')
  const paper = highlight?.style === 'underline' ? undefined : (highlight?.style === 'marker' ? MARKER_HEX : FILL_HEX)[highlight?.color]
  return contrast(ink, paper ?? '#ffffff') < minimum ? 'textColor' : null
}

// ─── Blocks ──────────────────────────────────────────────────────────────

const str = (v: unknown): string => (typeof v === 'string' ? v.trim() : '')
const fileName = (blockObject: any): string => str(blockObject?.content?.file_name)
const hasImage = (v: any): boolean => !!(v && (v.blockObject || str(v.url)))

const VIDEO_HOSTS = /^(https?:)?\/\/([\w-]+\.)*(youtube(-nocookie)?\.com|youtu\.be|vimeo\.com|loom\.com)\//i

/** What identifies the media in a block, so a review ends when it is replaced. */
export function mediaKey(node: PMNode): string {
  const a = node.attrs
  return str(a.blockObject?.block_uuid) || str(a.embedSourceUrl) || str(a.embedUrl)
}

/** Blocks whose paragraphs are page text, where a bold line can pose as a heading. */
const PAGE_PARENTS = new Set(['doc', 'column', 'tabItem', 'conditionalBlock'])
const MAX_FAKE_HEADING = 80

function isBoldLine(node: PMNode): boolean {
  if (node.type.name !== 'paragraph' || !node.childCount) return false
  const text = node.textContent.trim()
  if (text.length < 3 || text.length > MAX_FAKE_HEADING || /[.!?:;,…。！？：；،؛]$/.test(text)) return false
  let bold = true
  node.forEach((child) => {
    if (!child.isText) bold = false
    else if (child.text?.trim() && !child.marks.some((m) => m.type.name === 'bold')) bold = false
  })
  return bold
}

/** Every accessibility problem the page has, in reading order. */
export function checkDocument(doc: PMNode): A11yIssue[] {
  const issues: A11yIssue[] = []
  const add = (code: IssueCode, pos: number, issue: Partial<A11yIssue> = {}) => {
    const where = issue.field ? `${issue.field.attr}${issue.field.index ?? ''}` : ''
    issues.push({ id: `${code}:${pos}:${where}`, code, severity: RULES[code], pos, snippet: '', ...issue })
  }
  // The page name is the level 1 heading, so the page itself starts at 2.
  let lastLevel = 1

  const checkAlt = (pos: number, alt: string, issue: Partial<A11yIssue>) => {
    if (!alt) add('image_no_alt', pos, issue)
    else if (isWeakAlt(alt)) add('alt_weak', pos, { ...issue, snippet: alt, value: alt })
  }

  doc.descendants((node, pos, parent, index) => {
    const a = node.attrs
    switch (node.type.name) {
      case 'heading': {
        const text = node.textContent.trim()
        const level = Number(a.level) || 1
        if (!text && !node.childCount) {
          add('heading_empty', pos)
          break
        }
        if (level === 1) add('heading_h1', pos, { snippet: text, level: 2 })
        else if (level > lastLevel + 1) add('heading_skip', pos, { snippet: text, level: lastLevel + 1 })
        lastLevel = level
        break
      }
      case 'paragraph': {
        if (!parent || !PAGE_PARENTS.has(parent.type.name) || !isBoldLine(node)) break
        const next = index + 1 < parent.childCount ? parent.child(index + 1) : null
        // A heading introduces something; two bold lines in a row are a list or an address.
        if (next && next.textContent.trim() && next.type.name !== 'heading' && !isBoldLine(next)) {
          add('fake_heading', pos, { snippet: node.textContent.trim(), level: lastLevel === 1 ? 2 : 3 })
        }
        break
      }
      case 'blockImage': {
        if (!a.blockObject && !str(a.unsplash_url)) break
        if (a.decorative === true) break
        checkAlt(pos, str(a.alt), { snippet: str(a.caption) || fileName(a.blockObject), field: { attr: 'alt' } })
        break
      }
      case 'gallery':
        if (!Array.isArray(a.images)) break
        a.images.forEach((image: any, i: number) => {
          if (hasImage(image)) checkAlt(pos, str(image.alt), { snippet: str(image.caption) || fileName(image.blockObject), field: { attr: 'images', index: i, key: 'alt' } })
        })
        break
      case 'imageCompare':
        for (const side of ['before', 'after']) {
          const image = a[side]
          if (!hasImage(image)) continue
          checkAlt(pos, str(image.alt), { snippet: str(image.label) || fileName(image.blockObject), field: { attr: side, key: 'alt' } })
        }
        break
      case 'expHotspot':
      case 'expLabel':
        // Their picture is described by the block's title.
        if ((a.imageObject || str(a.imageUrl)) && !str(a.title)) add('activity_image_no_title', pos, { field: { attr: 'title' } })
        break
      case 'chart':
        if (a.data?.series?.length && !str(a.title)) add('chart_no_title', pos, { field: { attr: 'title' } })
        break
      case 'table': {
        const rows: PMNode[] = []
        node.forEach((row) => void rows.push(row))
        const isHeader = (cell: PMNode | null | undefined) => cell?.type.name === 'tableHeader'
        let headerRow = false
        rows[0]?.forEach((cell) => void (headerRow ||= isHeader(cell)))
        const headerColumn = rows.length > 1 && rows.every((row) => isHeader(row.firstChild))
        if (rows.length && !headerRow && !headerColumn) add('table_no_header', pos, { snippet: rows[0].textBetween(0, rows[0].content.size, ' ').trim().slice(0, 60) })
        break
      }
      case 'button': {
        const text = node.textContent.trim()
        const range = { to: pos + node.nodeSize - 1, field: { attr: 'text' } }
        if (!text) add('button_no_text', pos, range)
        else if (isVagueText(text)) add('vague_link', pos, { ...range, snippet: text, value: text })
        break
      }
      case 'blockEmbed': {
        const url = str(a.embedSourceUrl) || str(a.embedUrl)
        if (!url && !str(a.embedCode)) break
        if (!str(a.caption)) add('embed_no_title', pos, { snippet: url, field: { attr: 'caption' } })
        const source = mediaKey(node)
        if (VIDEO_HOSTS.test(url) && a.a11yChecked !== source) add('video_captions', pos, { snippet: str(a.caption) || url, source })
        break
      }
      case 'blockH5P':
        if (str(a.h5pUrl) && !str(a.title)) add('embed_no_title', pos, { snippet: str(a.h5pUrl), field: { attr: 'title' } })
        break
      case 'blockAudio':
        if (a.blockObject && !str(a.transcript)) add('audio_no_transcript', pos, { snippet: str(a.caption) || fileName(a.blockObject) })
        break
      case 'blockVideo':
      case 'blockPDF': {
        const source = mediaKey(node)
        if (!a.blockObject || (source && a.a11yChecked === source)) break
        add(node.type.name === 'blockVideo' ? 'video_captions' : 'pdf_review', pos, { snippet: str(a.caption) || fileName(a.blockObject), source: source || undefined })
        break
      }
      case 'youtube':
        // An older block with no place to note that it was checked.
        if (str(a.src)) add('video_captions', pos, { snippet: str(a.src) })
        break
    }
    if (node.isTextblock) checkRunningText(node, pos, add)
    return true
  })
  return issues
}

type Add = (_code: IssueCode, _pos: number, _issue?: Partial<A11yIssue>) => void

/** Links and colours, joined across neighbouring pieces of styled text. */
function checkRunningText(block: PMNode, blockPos: number, add: Add) {
  let link: { href: string; from: number; to: number; text: string; plain: boolean } | null = null
  let faint: { mark: 'textColor' | 'textEffect'; from: number; to: number; text: string } | null = null
  const minimum = block.type.name === 'heading' && Number(block.attrs.level) <= 2 ? 3 : 4.5

  const endLink = () => {
    if (link?.plain) {
      const range = { to: link.to, snippet: link.text.trim(), value: link.text.trim(), field: { attr: 'text' } }
      if (isVagueText(link.text)) add('vague_link', link.from, range)
      else if (isUrlText(link.text)) add('link_url', link.from, range)
    }
    link = null
  }
  const endFaint = () => {
    if (faint?.text.trim()) add('low_contrast', faint.from, { to: faint.to, snippet: faint.text.trim().slice(0, 80), mark: faint.mark })
    faint = null
  }

  block.forEach((child, offset) => {
    const from = blockPos + 1 + offset
    const to = from + child.nodeSize
    const text = child.text ?? ''

    const href = child.marks.find((m) => m.type.name === 'link')?.attrs.href
    if (link && link.href !== href) endLink()
    if (href) {
      // A variable or formula inside the link may say where it goes: leave it alone.
      if (link) Object.assign(link, { to, text: link.text + text, plain: link.plain && child.isText })
      else link = { href, from, to, text, plain: child.isText }
    }

    const mark = child.isText ? faintStyle(child, minimum) : null
    if (faint && faint.mark !== mark) endFaint()
    if (mark) {
      if (faint) Object.assign(faint, { to, text: faint.text + text })
      else faint = { mark, from, to, text }
    }
  })
  endLink()
  endFaint()
}

/** What the header badge counts: review items are questions, not problems. */
export const countProblems = (issues: A11yIssue[]): number => issues.filter((i) => i.severity !== 'review').length
