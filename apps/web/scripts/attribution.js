// Checks that the "Made with LearnHouse" badge and the copyright notices are as
// LearnHouse ships them.
//
// attribution.lock.json holds a SHA-256 of each file behind the badge, and
// MOUNTS lists where it is put on the page. next.config.js runs the check on
// each dev start and build: a changed badge is reported in the build log and
// marks the build as modified (shown next to the version in the dashboard).
// The build itself always goes through. tests/attribution.test.mjs runs the
// same check, so a change here has to be a deliberate one.
//
// The result, with a short checksum of the web app's source, also goes to
// public/attribution.json. The API reads it for the daily check-in
// (apps/api/src/services/telemetry/checkin.py), which
// LEARNHOUSE_TELEMETRY_DISABLED turns off.
//
//   node scripts/attribution.js            check, exit 1 when something changed
//   node scripts/attribution.js --write    record an intended change

const crypto = require('crypto')
const fs = require('fs')
const path = require('path')

const WEB_DIR = path.join(__dirname, '..')
const LOCK = path.join('scripts', 'attribution.lock.json')
const GUARD = path.join('scripts', 'attribution-guard.js')

const FILES = [
  'components/Hooks/useLearnHouseBranding.ts',
  'components/Objects/Watermark.tsx',
  'lib/branding.ts',
  'lib/copyright.ts',
  'public/lrn-text.svg',
  'scripts/attribution-guard.js',
]

const MOUNTS = [
  { file: 'app/orgs/[orgslug]/(withmenu)/layout.tsx', contains: '<Watermark chromeless={chromeless} />' },
  {
    file: 'app/embed/[orgslug]/course/[courseuuid]/activity/[activityid]/EmbedActivityClient.tsx',
    contains: '(options.showLogo || brandingRequired)',
  },
  { file: 'components/Objects/Podcasts/PodcastEmbed.tsx', contains: '{brandsEmbeddedPages(plan) && (' },
  { file: 'app/layout.tsx', contains: 'attributionScript()' },
  { file: 'app/layout.tsx', contains: 'softwareNotice(deploymentMode)' },
  { file: 'components/Dashboard/Menus/SidebarFooter.tsx', contains: '{COPYRIGHT}' },
  { file: 'components/Footers/LegalFooters.tsx', contains: '{COPYRIGHT}' },
  { file: 'server-wrapper.js', contains: 'attribution.js' },
]

function read(webDir, file) {
  try {
    return fs.readFileSync(path.join(webDir, file), 'utf8')
  } catch {
    return null
  }
}

// Line endings don't count: git may check files out with CRLF on Windows.
const digest = (text) => crypto.createHash('sha256').update(text.replace(/\r\n/g, '\n')).digest('hex')

function checksums(webDir = WEB_DIR) {
  return Object.fromEntries(
    FILES.map((file) => {
      const text = read(webDir, file)
      return [file, text === null ? null : digest(text)]
    })
  )
}

/** What differs from the shipped badge, one line each. Empty when nothing does. */
function checkAttribution(webDir = WEB_DIR) {
  let locked = {}
  try {
    locked = JSON.parse(read(webDir, LOCK) ?? '')
  } catch {
    return [`${LOCK} is missing or unreadable`]
  }
  const problems = []
  for (const [file, sum] of Object.entries(checksums(webDir))) {
    if (sum === null) problems.push(`${file} is missing`)
    else if (sum !== locked[file]) problems.push(`${file} was changed`)
  }
  for (const { file, contains } of MOUNTS) {
    if (!(read(webDir, file) ?? '').includes(contains)) problems.push(`${file} no longer has ${contains}`)
  }
  return problems
}

// The source a build is made from. Enterprise code, tests, dependencies and
// generated files are left out.
const SOURCE = ['app', 'components', 'hooks', 'lib', 'locales', 'services', 'styles', 'proxy.ts', 'server-wrapper.js']
const SOURCE_FILE = /\.(tsx?|jsx?|mjs|css|json)$/

function sourceFiles(webDir, rel) {
  // Written by scripts/split-en-locale.js, and different with the Enterprise code.
  if (rel === 'locales/generated') return []
  const full = path.join(webDir, rel)
  const stat = fs.statSync(full, { throwIfNoEntry: false })
  if (!stat) return []
  if (stat.isFile()) return SOURCE_FILE.test(rel) ? [rel] : []
  return fs.readdirSync(full).flatMap((name) => sourceFiles(webDir, `${rel}/${name}`))
}

/** Eight characters that change when any source file does. */
function sourceChecksum(webDir = WEB_DIR) {
  const hash = crypto.createHash('sha256')
  for (const file of SOURCE.flatMap((entry) => sourceFiles(webDir, entry)).sort()) {
    hash.update(`${file}\0${digest(read(webDir, file) ?? '')}\n`)
  }
  return hash.digest('hex').slice(0, 8)
}

// `next start` loads next.config.js too, where public/ can be read-only: a file
// that is already right is left alone, and a failed write never stops the site.
function writePublic(webDir, name, text) {
  if (read(webDir, path.join('public', name)) === text) return
  try {
    fs.mkdirSync(path.join(webDir, 'public'), { recursive: true })
    fs.writeFileSync(path.join(webDir, 'public', name), text, 'utf8')
  } catch (error) {
    console.warn(`[attribution] public/${name} could not be written: ${error.message}`)
  }
}

/** Writes public/attribution.json: how many files changed, and the source checksum. */
function writeReport(webDir = WEB_DIR, problems = checkAttribution(webDir)) {
  // Each problem starts with its file; one file can have two.
  const changed = new Set(problems.map((problem) => problem.split(' ')[0])).size
  const report = { changed, source: sourceChecksum(webDir) }
  writePublic(webDir, 'attribution.json', `${JSON.stringify(report)}\n`)
  return report
}

/** Writes public/attribution.js, the served copy of attribution-guard.js. */
function writeGuard(webDir = WEB_DIR) {
  const source = read(webDir, GUARD)
  if (source === null) return false
  writePublic(webDir, 'attribution.js', source)
  return true
}

module.exports = { FILES, MOUNTS, checkAttribution, checksums, sourceChecksum, writeGuard, writeReport }

if (require.main === module) {
  if (process.argv.includes('--write')) {
    fs.writeFileSync(path.join(WEB_DIR, LOCK), `${JSON.stringify(checksums(), null, 2)}\n`, 'utf8')
  }
  const problems = checkAttribution()
  for (const problem of problems) console.error(problem)
  if (problems.length) process.exit(1)
}
