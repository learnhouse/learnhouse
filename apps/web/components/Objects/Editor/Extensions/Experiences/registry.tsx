/*
 The Experiences family, as the slash menu and the toolbar gallery list it.

 Each entry inserts its block filled in with a short, translated example, so
 an author sees a working exercise first and edits it rather than starting
 from an empty form. Scenarios and Flashcards are older nodes and keep their
 node names (`scenarios`, `flipcardGrid`) and slash ids.
*/
import React from 'react'
import type { TFunction } from 'i18next'
import { Cards, GitBranch } from '@phosphor-icons/react'
import type { BlockTone } from '@components/Objects/Editor/Blocks/ui/BlockChrome'
import { eeExperienceEntries } from '@ee/components/Objects/Editor/Extensions/Experiences/entries'

export type T = TFunction | ((_key: string, _fallback?: any) => string)

export interface ExperienceEntry {
  id: string
  nodeName: string
  /** Slash command id (kept stable for the older blocks). */
  slashId: string
  titleKey: string
  descriptionKey: string
  /** English fallbacks (search, and before translations load). */
  title: string
  description: string
  icon: React.ComponentType<{ size?: number | string; weight?: any; className?: string }>
  tone: BlockTone
  keywords: string[]
  /** The node JSON inserted, with a fresh blockId. */
  defaultContent: (_t: T) => Record<string, any>
}

const k = (block: string, key: string) => `editor.experiences.${block}.example.${key}`

function tr(t: T, key: string, fallback: string): string {
  const out = (t as any)(key, fallback)
  return typeof out === 'string' && out && out !== key ? out : fallback
}

function scenariosContent(t: T) {
  const s = (key: string, en: string) => tr(t, k('scenarios', key), en)
  return {
    type: 'scenarios',
    attrs: {
      title: s('title', 'A late order'),
      scenarios: [
        {
          id: '1',
          text: s('step1', 'A customer calls, upset that their order is a week late. What do you say first?'),
          imageUrl: '',
          options: [
            { id: 'opt1', text: s('step1_a', 'Apologise and ask for the order number'), nextScenarioId: '2' },
            { id: 'opt2', text: s('step1_b', 'Explain that delays happen'), nextScenarioId: '3' },
          ],
        },
        {
          id: '2',
          text: s('step2', 'You find the parcel stuck at the depot. What do you offer?'),
          imageUrl: '',
          options: [
            { id: 'opt3', text: s('step2_a', 'Free express delivery tomorrow'), nextScenarioId: null },
            { id: 'opt4', text: s('step2_b', 'Ask them to wait another week'), nextScenarioId: null },
          ],
        },
        {
          id: '3',
          text: s('step3', 'The customer gets more upset. What now?'),
          imageUrl: '',
          options: [
            { id: 'opt5', text: s('step3_a', 'Apologise and ask for the order number'), nextScenarioId: '2' },
            { id: 'opt6', text: s('step3_b', 'End the call'), nextScenarioId: null },
          ],
        },
      ],
      currentScenarioId: '1',
    },
  }
}

function flashcardsContent(t: T) {
  const card = (key: string, q: string, a: string) => ({
    type: 'flipcard',
    attrs: {
      question: tr(t, k('flashcards', `${key}_q`), q),
      answer: tr(t, k('flashcards', `${key}_a`), a),
      color: 'blue',
      alignment: 'center',
      size: 'medium',
    },
  })
  return {
    type: 'flipcardGrid',
    attrs: { columns: 2, title: tr(t, k('flashcards', 'title'), 'Cell biology') },
    content: [
      card('c1', 'Cell', 'The smallest living unit of every organism.'),
      card('c2', 'Nucleus', 'Holds the cell’s DNA and controls what it does.'),
      card('c3', 'Mitochondria', 'Turn food into energy the cell can use.'),
      card('c4', 'Membrane', 'Controls what goes in and out of the cell.'),
    ],
  }
}

export const experienceRegistry: ExperienceEntry[] = [
  {
    id: 'scenarios',
    nodeName: 'scenarios',
    slashId: 'scenarios',
    titleKey: 'editor.experiences.scenarios.title',
    descriptionKey: 'editor.experiences.scenarios.description',
    title: 'Scenarios',
    description: 'Practise decisions in a branching story.',
    icon: GitBranch,
    tone: 'interactive',
    keywords: ['scenarios', 'scenario', 'branching', 'interactive', 'choice', 'story', 'chat', 'roleplay'],
    defaultContent: scenariosContent,
  },
  {
    id: 'flashcards',
    nodeName: 'flipcardGrid',
    slashId: 'flipcardGrid',
    titleKey: 'editor.experiences.flashcards.title',
    descriptionKey: 'editor.experiences.flashcards.description',
    title: 'Flashcards',
    description: 'Flip cards to recall terms and study what you missed.',
    icon: Cards,
    tone: 'interactive',
    keywords: ['flipcard', 'flashcard', 'flashcards', 'cards', 'deck', 'grid', 'study', 'memory'],
    defaultContent: flashcardsContent,
  },
  ...eeExperienceEntries,
]

export function experienceById(id: string): ExperienceEntry | undefined {
  return experienceRegistry.find((e) => e.id === id)
}

/**
 Insert an entry's example block at the editor's selection. When a whole
 block is selected (tiptap leaves the block it just inserted selected), the
 new one goes after it instead of replacing it, so picking a second
 experience from the gallery never wipes out the first.
*/
export function insertExperience(editor: { chain: () => any; state?: any }, entry: ExperienceEntry, t: T): boolean {
  const selection = editor.state?.selection
  const chain = editor.chain().focus()
  if (selection?.node) return chain.insertContentAt(selection.to, entry.defaultContent(t)).run()
  return chain.insertContent(entry.defaultContent(t)).run()
}
