import { describe, expect, test } from 'bun:test'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

// A language is registered in several places. One that is missing somewhere
// still works, only partly: English dates, English emails, or a choice the
// server refuses. So every list must name the same languages.
const root = join(import.meta.dir, '..')
const read = (p) => readFileSync(join(root, p), 'utf8')
const files = readdirSync(join(root, 'locales')).filter((f) => f.endsWith('.json')).map((f) => f.slice(0, -5)).sort()
const codes = (text, re) => [...text.matchAll(re)].map((m) => m[1]).sort()
const slice = (text, from, to) => text.slice(text.indexOf(from), text.indexOf(to, text.indexOf(from)))

const load = (code) => JSON.parse(read(`locales/${code}.json`))
const flat = (tree, prefix = '', out = {}) => {
  for (const [k, v] of Object.entries(tree)) {
    if (v && typeof v === 'object') flat(v, `${prefix}${k}.`, out)
    else out[prefix + k] = v
  }
  return out
}
const names = (s) => [...new Set([...String(s).matchAll(/\{\{\s*(\w+)/g)].map((m) => m[1]))].sort()

describe('language registry', () => {
  const withoutEnglish = files.filter((c) => c !== 'en')

  test('the language menu lists every locale file', () => {
    expect(codes(read('lib/languages.ts'), /code: '(\w+)'/g)).toEqual(files)
  })

  test('every language has date names', () => {
    expect(codes(read('lib/format.ts'), /import\('dayjs\/locale\/(\w+)'\)/g)).toEqual(withoutEnglish)
  })

  test('courses and the API offer the same languages', () => {
    const model = read('components/Dashboard/Pages/Course/EditCourseLanguages/courseLanguagesModel.ts')
    expect(codes(slice(model, 'UI_LOCALES', ']'), /'(\w+)'/g)).toEqual(files)
    const api = read('../api/src/services/courses/translations/locales.py')
    expect(codes(slice(api, 'UI_LOCALES', ')'), /"(\w+)"/g)).toEqual(files)
  })

  test('every language has a name in every language', () => {
    const keys = codes(read('lib/languages.ts'), /translationKey: 'common\.(\w+)'/g)
    for (const code of files) {
      const common = load(code).common
      expect({ code, missing: keys.filter((k) => !common[k]) }).toEqual({ code, missing: [] })
    }
  })
})

describe('translated strings', () => {
  const en = flat(load('en'))

  // English may leave the number out of its singular ("1 day"), so a plural
  // form is compared with all the English forms of its key.
  const base = (k) => k.replace(/_(zero|one|two|few|many|other)$/, '')
  const allowed = {}
  for (const [k, v] of Object.entries(en)) allowed[base(k)] = [...(allowed[base(k)] ?? []), ...names(v)]

  // A value English does not pass shows up as raw {{text}} on screen.
  for (const code of files.filter((c) => c !== 'en')) {
    test(`${code}.json uses only the values English has`, () => {
      const loc = flat(load(code))
      expect(Object.keys(loc).filter((k) => allowed[base(k)] && names(loc[k]).some((n) => !allowed[base(k)].includes(n)))).toEqual([])
    })
  }
})
