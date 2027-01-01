// Built-in templates every organization starts with: small, working examples
// of dynamic content that authors can insert and adapt. Not stored, not
// deletable; saved templates sit next to them.
import type { TFunction } from 'i18next'
import type { EditorTemplate } from '@services/courses/dynamicContent'

const text = (value: string) => ({ type: 'text', text: value })
const variable = (path: string, fallback = '') => ({ type: 'dynamicVariable', attrs: { path, fallback, format: null } })
const block = (label: string, rules: any, content: any[], hiddenMessage = '') => ({
  type: 'conditionalBlock',
  attrs: { rules, label, hiddenMessage },
  content,
})
const doc = (...content: any[]) => ({ type: 'doc', content })

// A sentence with variables in it. The translation marks each one as <name/>,
// so every language puts them where its grammar needs them.
function sentence(value: string, variables: Record<string, any> = {}) {
  const content = value
    .split(/(<\w+\/>)/)
    .filter(Boolean)
    .map((part) => variables[part.slice(1, -2)] ?? text(part))
  return { type: 'paragraph', content }
}

const half = { match: 'all', conditions: [{ field: 'user.bucket', op: 'lt', value: 50 }] }

/** The starters in the author's language. Pass i18next's t. */
export function starterTemplates(t: TFunction): EditorTemplate[] {
  const starter = (id: string, content: (_s: (_key: string) => string) => any): EditorTemplate => {
    const s = (key: string) => t(`editor.starter_templates.${id}.${key}`) as string
    return {
      id: 0,
      template_uuid: `starter:${id}`,
      org_id: 0,
      creator_id: null,
      name: s('name'),
      description: s('description'),
      kind: 'block',
      content: content(s),
      creation_date: '',
      update_date: '',
    }
  }
  const friend = t('editor.starter_templates.friend') as string

  return [
    starter('welcome', (s) =>
      doc(sentence(s('text'), {
        name: variable('user.first_name', s('name_fallback')),
        percent: variable('progress.percent'),
        course: variable('course.name'),
      }))
    ),
    starter('drip', (s) =>
      doc(block(
        s('label'),
        { match: 'all', conditions: [{ field: 'course.enrolled', op: 'is_true' }, { field: 'enrollment.days', op: 'gte', value: 7 }] },
        [sentence(s('text'))],
        s('hidden_message'),
      ))
    ),
    starter('ab', (s) =>
      doc(
        block(s('label_a'), half, [sentence(s('text_a'))]),
        block(s('label_b'), { ...half, negate: true }, [sentence(s('text_b'))]),
      )
    ),
    starter('nudge', (s) =>
      doc(block(
        s('label'),
        { match: 'all', conditions: [{ field: 'course.enrolled', op: 'is_true' }, { field: 'progress.percent', op: 'lt', value: 50 }] },
        [sentence(s('text'), { remaining: variable('progress.remaining'), name: variable('user.first_name', friend) })],
      ))
    ),
    starter('complete', (s) =>
      doc(block(
        s('label'),
        { match: 'all', conditions: [{ field: 'course.completed', op: 'is_true' }] },
        [sentence(s('text'), { name: variable('user.first_name'), course: variable('course.name') })],
      ))
    ),
    starter('certified', (s) =>
      doc(block(
        s('label'),
        { match: 'all', conditions: [{ field: 'course.certified', op: 'is_true' }] },
        [sentence(s('text'), { name: variable('user.first_name'), date: variable('certificate.date') })],
        s('hidden_message'),
      ))
    ),
    starter('assignments', (s) =>
      doc(block(
        s('label'),
        { match: 'all', conditions: [{ field: 'course.enrolled', op: 'is_true' }] },
        [sentence(s('text'), {
          submitted: variable('assignments.submitted'),
          total: variable('assignments.total'),
          grade: variable('assignments.average_grade', s('no_grade')),
        })],
      ))
    ),
    starter('community', (s) =>
      doc(block(
        s('label'),
        { match: 'all', conditions: [{ field: 'user.signed_in', op: 'is_true' }, { field: 'community.posts', op: 'eq', value: 0 }] },
        [sentence(s('text'), { name: variable('user.first_name', friend) })],
      ))
    ),
    starter('visitors', (s) =>
      doc(block(
        s('label'),
        { match: 'all', conditions: [{ field: 'user.signed_in', op: 'is_false' }] },
        [sentence(s('text'))],
      ))
    ),
    // The buddy's name is a fill-in field: {{field.buddy_name}} has to survive
    // translation, so it is put back in here instead of living in the strings.
    starter('buddy', (s) => doc(sentence(s('text').replace('<buddy/>', '{{field.buddy_name}}')))),
  ]
}

export function isStarter(template: EditorTemplate): boolean {
  return template.template_uuid.startsWith('starter:')
}
