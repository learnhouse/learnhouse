// Splits locales/en.json (with the Enterprise Edition's own locales/en.json
// merged over it, when that is installed) into the strings public and learner pages can render
// (en.core.json, bundled with every page) and the strings only the admin areas
// use (en.admin.json, loaded when one of those areas opens).
//
// How "can render" is decided: every route file outside the admin areas is an
// entry. Everything those entries import, statically or with import(), is
// followed through the tsconfig aliases. Any string literal in those files that
// names a key, a subtree, or a key prefix keeps that part of the dictionary in
// core. Anything no learner-reachable file can name goes to the admin file.
// When in doubt a string stays in core: a miss here would show an empty label
// on a public page, a false keep only costs bytes.
//
// Runs from next.config.js on every dev start and build, so it never goes stale.
// Also importable from tests: splitEnLocale({ webDir, write: false }).

const fs = require('fs')
const path = require('path')

// Route areas whose pages wait for en.admin.json (see components/Contexts/AdminStrings).
const ADMIN_ROUTE_DIRS = [
  'app/orgs/[orgslug]/dash',
  'app/editor',
  'app/backoffice',
]

const ROUTE_FILE = /^(page|layout|template|loading|error|global-error|not-found|default|route)\.(t|j)sx?$/
const SOURCE_EXT = ['.tsx', '.ts', '.jsx', '.js', '.mjs']
const SOURCE_DIRS = ['app', 'components', 'hooks', 'lib', 'services']

function walk(dir, out = []) {
  let entries
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true })
  } catch {
    return out
  }
  for (const e of entries) {
    if (e.name === 'node_modules' || e.name.startsWith('.')) continue
    const p = path.join(dir, e.name)
    if (e.isDirectory()) walk(p, out)
    else if (SOURCE_EXT.includes(path.extname(e.name)) && !/\.(test|spec)\.[cm]?[jt]sx?$/.test(e.name)) out.push(p)
  }
  return out
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'))
}

function eeTargetDir(webDir) {
  const forcedOff = process.env.LEARNHOUSE_DISABLE_EE === '1' || process.env.LEARNHOUSE_PUBLIC === 'true'
  const ee = path.join(webDir, 'ee')
  const enabled = !forcedOff && fs.existsSync(path.join(ee, 'services', 'tenancy', 'resolveMulti.server.ts'))
  return enabled ? ee : path.join(webDir, 'ee-stub')
}

function makeResolver(webDir) {
  const eeDir = eeTargetDir(webDir)
  const aliases = [
    ['@components/', path.join(webDir, 'components/')],
    ['@public/', path.join(webDir, 'public/')],
    ['@images/', path.join(webDir, 'public/img/')],
    ['@styles/', path.join(webDir, 'styles/')],
    ['@services/', path.join(webDir, 'services/')],
    ['@editor/', path.join(webDir, 'components/Objects/Editor/')],
    ['@hooks/', path.join(webDir, 'components/Hooks/')],
    ['@lib/', path.join(webDir, 'lib/')],
    ['@ee/', eeDir + path.sep],
    ['@/', webDir + path.sep],
    ['app/', path.join(webDir, 'app/')],
  ]
  const tryFile = (base) => {
    if (fs.existsSync(base) && fs.statSync(base).isFile()) return base
    for (const ext of SOURCE_EXT) if (fs.existsSync(base + ext)) return base + ext
    for (const ext of SOURCE_EXT) {
      const idx = path.join(base, 'index' + ext)
      if (fs.existsSync(idx)) return idx
    }
    return null
  }
  return (spec, fromFile) => {
    if (spec.startsWith('.')) return tryFile(path.resolve(path.dirname(fromFile), spec))
    for (const [prefix, target] of aliases) {
      if (spec.startsWith(prefix)) return tryFile(target + spec.slice(prefix.length))
    }
    return null // a package
  }
}

const IMPORT_RE = /(?:import|export)\s[^'"`;]*?from\s*['"]([^'"]+)['"]|import\s*['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)|require\(\s*['"]([^'"]+)['"]\s*\)/g

function importsOf(src) {
  const out = []
  let m
  IMPORT_RE.lastIndex = 0
  while ((m = IMPORT_RE.exec(src))) out.push(m[1] || m[2] || m[3] || m[4])
  return out
}

/** Every string a file could hand to t(): quoted literals and template literals. */
function literalsOf(src) {
  const plain = []
  const templates = []
  const re = /'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g
  let m
  while ((m = re.exec(src))) {
    if (m[3] !== undefined) {
      if (m[3].includes('${')) templates.push(m[3])
      else plain.push(m[3])
    } else plain.push(m[1] !== undefined ? m[1] : m[2])
  }
  return { plain, templates }
}

function flatten(obj, prefix = '', out = new Map()) {
  for (const [k, v] of Object.entries(obj)) {
    const p = prefix ? `${prefix}.${k}` : k
    if (v && typeof v === 'object' && !Array.isArray(v)) flatten(v, p, out)
    else out.set(p, v)
  }
  return out
}

function setPath(obj, keyPath, value) {
  const parts = keyPath.split('.')
  let cur = obj
  for (let i = 0; i < parts.length - 1; i++) {
    if (!cur[parts[i]] || typeof cur[parts[i]] !== 'object') cur[parts[i]] = {}
    cur = cur[parts[i]]
  }
  cur[parts[parts.length - 1]] = value
}

function splitEnLocale({ webDir, write = true, outDir } = {}) {
  webDir = webDir || path.resolve(__dirname, '..')
  outDir = outDir || path.join(webDir, 'locales', 'generated')
  const en = readJson(path.join(webDir, 'locales', 'en.json'))
  const editionEn = path.join(eeTargetDir(webDir), 'locales', 'en.json')
  if (fs.existsSync(editionEn)) {
    for (const [k, v] of flatten(readJson(editionEn))) setPath(en, k, v)
  }
  const leaves = flatten(en)
  const leafKeys = [...leaves.keys()]
  const nodes = new Set()
  for (const k of leafKeys) {
    const parts = k.split('.')
    for (let i = 1; i < parts.length; i++) nodes.add(parts.slice(0, i).join('.'))
  }
  const topLevel = new Set(Object.keys(en))

  // --- reachability from learner-facing routes
  const resolve = makeResolver(webDir)
  const files = SOURCE_DIRS.flatMap((d) => walk(path.join(webDir, d)))
  const eeDir = eeTargetDir(webDir)
  files.push(...walk(eeDir))
  const isAdminRoute = (f) => {
    const rel = path.relative(webDir, f).split(path.sep).join('/')
    return ADMIN_ROUTE_DIRS.some((d) => rel === d || rel.startsWith(d + '/'))
  }
  const entries = files.filter((f) => {
    const rel = path.relative(webDir, f).split(path.sep).join('/')
    return rel.startsWith('app/') && ROUTE_FILE.test(path.basename(f)) && !isAdminRoute(f)
  })
  // proxy and instrumentation run outside routes
  for (const extra of ['proxy.ts', 'instrumentation-client.ts', 'instrumentation.ts']) {
    const p = path.join(webDir, extra)
    if (fs.existsSync(p)) entries.push(p)
  }
  const reachable = new Set()
  const queue = [...entries]
  const srcCache = new Map()
  const read = (f) => {
    if (!srcCache.has(f)) srcCache.set(f, fs.readFileSync(f, 'utf8'))
    return srcCache.get(f)
  }
  while (queue.length) {
    const f = queue.pop()
    if (reachable.has(f)) continue
    reachable.add(f)
    let src
    try {
      src = read(f)
    } catch {
      continue
    }
    for (const spec of importsOf(src)) {
      const r = resolve(spec, f)
      if (r && SOURCE_EXT.includes(path.extname(r)) && !reachable.has(r)) queue.push(r)
    }
  }

  // --- which keys can those files name
  // Collect references first, then resolve them in one pass over the keys.
  const leavesUnder = new Map() // node -> its leaf keys
  for (const k of leafKeys) {
    const parts = k.split('.')
    for (let i = 1; i <= parts.length; i++) {
      const p = parts.slice(0, i).join('.')
      if (!leavesUnder.has(p)) leavesUnder.set(p, [])
      leavesUnder.get(p).push(k)
    }
  }
  const keep = new Set()
  const keepSubtree = (prefix) => {
    for (const k of leavesUnder.get(prefix) || []) keep.add(k)
  }
  // key_one, key_other, key_male: siblings that only add a suffix
  const variantsOf = new Map()
  for (const k of leafKeys) {
    // The base need not exist as its own key (plural-only keys).
    const m = k.match(/^(.*?)_[A-Za-z0-9]+$/)
    if (m) {
      if (!variantsOf.has(m[1])) variantsOf.set(m[1], [])
      variantsOf.get(m[1]).push(k)
    }
  }
  const keepLeaf = (k) => {
    if (leaves.has(k)) keep.add(k)
    for (const v of variantsOf.get(k) || []) keep.add(v)
  }
  const tails = new Set()
  const mids = new Set()
  for (const f of reachable) {
    let src
    try {
      src = read(f)
    } catch {
      continue
    }
    const { plain, templates } = literalsOf(src)
    for (const s of plain) {
      if (!s || s.length > 200 || /\s/.test(s)) continue
      if (leaves.has(s) || variantsOf.has(s)) keepLeaf(s)
      if (nodes.has(s)) {
        // A bare top-level section name ("courses") is a common word; only a
        // dotted path is clearly a key reference. keyPrefix options always use
        // the dotted form in this codebase.
        if (s.includes('.') || !topLevel.has(s)) keepSubtree(s)
      } else if (s.endsWith('.') && nodes.has(s.slice(0, -1))) keepSubtree(s.slice(0, -1))
      else if (s.startsWith('.') && s.length > 1) tails.add(s) // `${ns}` + '.title'
    }
    for (const t of templates) {
      const head = t.slice(0, t.indexOf('${'))
      if (head.includes('.')) {
        const prefix = head.slice(0, head.lastIndexOf('.'))
        if (nodes.has(prefix) || leaves.has(prefix)) keepSubtree(prefix)
      } else if (head && nodes.has(head)) keepSubtree(head)
      const tail = t.slice(t.lastIndexOf('}') + 1)
      if (tail.startsWith('.') && tail.length > 1 && !/\s/.test(tail)) tails.add(tail)
      // `${x}.foo.${y}`: anything containing .foo.
      for (const part of t.split(/\$\{[^}]*\}/)) {
        if (part.startsWith('.') && part.endsWith('.') && part.length > 2 && !/\s/.test(part)) mids.add(part)
      }
    }
  }
  if (tails.size || mids.size) {
    const tailList = [...tails]
    const midList = [...mids]
    for (const k of leafKeys) {
      if (keep.has(k)) continue
      for (const tail of tailList) if (k.endsWith(tail)) { keepLeaf(k); break }
      if (keep.has(k)) continue
      for (const mid of midList) if (k.includes(mid)) { keep.add(k); break }
    }
  }

  // --- build the two files
  const core = {}
  const admin = {}
  for (const [k, v] of leaves) setPath(keep.has(k) ? core : admin, k, v)
  const stats = {
    keys: leafKeys.length,
    coreKeys: keep.size,
    adminKeys: leafKeys.length - keep.size,
    coreBytes: JSON.stringify(core).length,
    adminBytes: JSON.stringify(admin).length,
    reachableFiles: reachable.size,
  }
  if (write) {
    fs.mkdirSync(outDir, { recursive: true })
    const writeIfChanged = (file, data) => {
      const text = JSON.stringify(data)
      try {
        if (fs.readFileSync(file, 'utf8') === text) return
      } catch {
        // Not written yet
      }
      fs.writeFileSync(file, text)
    }
    writeIfChanged(path.join(outDir, 'en.full.json'), en)
    writeIfChanged(path.join(outDir, 'en.core.json'), core)
    writeIfChanged(path.join(outDir, 'en.admin.json'), admin)
  }
  return { core, admin, full: en, stats, reachable }
}

module.exports = { splitEnLocale, ADMIN_ROUTE_DIRS }

if (require.main === module) {
  const { stats } = splitEnLocale({ write: process.argv.includes('--write') })
  console.log(JSON.stringify(stats, null, 2))
}
