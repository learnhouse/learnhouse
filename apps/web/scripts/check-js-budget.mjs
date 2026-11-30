#!/usr/bin/env node
// First-load JavaScript per route, read from a finished `next build`, checked
// against scripts/js-budget.json. Fails when a route grows past its budget, so
// a heavy import on a public page shows up in the PR that adds it.
//
//   node scripts/check-js-budget.mjs            check against the budget
//   node scripts/check-js-budget.mjs --report   print sizes, never fail
//   node scripts/check-js-budget.mjs --write    rewrite the budget from this build (+10% headroom)
//
// "First load" is what the browser downloads before the route can hydrate: the
// root main files plus every chunk the route's layouts, page and boundaries
// list in its client reference manifest. Sizes are gzip level 9, the way CDNs
// and our Envoy compress.

import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { fileURLToPath } from 'node:url'

const webDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const nextDir = path.join(webDir, '.next')
const budgetFile = path.join(webDir, 'scripts', 'js-budget.json')
const HEADROOM = 1.1

// Routes that matter for learners and admins. Keys are app directory route
// paths as Next names them in .next/server/app.
export const TRACKED_ROUTES = [
  '/orgs/[orgslug]/(withmenu)/page',
  '/orgs/[orgslug]/(withmenu)/courses/page',
  '/orgs/[orgslug]/(withmenu)/course/[courseuuid]/page',
  '/orgs/[orgslug]/(withmenu)/course/[courseuuid]/activity/[activityid]/page',
  '/orgs/[orgslug]/(withmenu)/search/page',
  '/auth/login/page',
  '/auth/signup/page',
  '/orgs/[orgslug]/dash/page',
  '/orgs/[orgslug]/dash/courses/page',
  '/editor/course/[courseid]/activity/[activityuuid]/edit/page',
]

const gzCache = new Map()
function gzipSize(rel) {
  if (gzCache.has(rel)) return gzCache.get(rel)
  const file = path.join(nextDir, rel.replace(/^\/?_next\//, ''))
  const size = fs.existsSync(file) ? zlib.gzipSync(fs.readFileSync(file), { level: 9 }).length : 0
  gzCache.set(rel, size)
  return size
}

function readManifest(route) {
  const file = path.join(nextDir, 'server', 'app', `${route}_client-reference-manifest.js`)
  if (!fs.existsSync(file)) return null
  // The file is `globalThis.__RSC_MANIFEST["<route>"] = {…json…};`. Read the
  // JSON part instead of evaluating the file.
  const text = fs.readFileSync(file, 'utf8')
  const marker = `__RSC_MANIFEST[${JSON.stringify(route)}] = `
  const start = text.indexOf(marker)
  if (start === -1) return null
  const json = text.slice(start + marker.length).trim().replace(/;$/, '')
  try {
    return JSON.parse(json)
  } catch {
    return null
  }
}

/** Segment entries that load with this route: every layout, template, loading,
 *  error and not-found from the root down, plus the page. */
function entriesFor(route, manifest) {
  const segments = route.replace(/\/page$/, '').split('/').filter(Boolean)
  const dirs = ['']
  for (let i = 1; i <= segments.length; i++) dirs.push('/' + segments.slice(0, i).join('/'))
  const wanted = new Set()
  for (const d of dirs) {
    for (const kind of ['layout', 'template', 'loading', 'error', 'not-found']) wanted.add(`app${d}/${kind}`)
  }
  wanted.add(`app${route}`)
  const files = new Set()
  for (const [key, list] of Object.entries(manifest.entryJSFiles ?? {})) {
    const appPath = key.slice(key.indexOf('/app/') + 1)
    if (wanted.has(appPath)) for (const f of list) files.add(f)
  }
  return files
}

export function measure() {
  const buildManifest = JSON.parse(fs.readFileSync(path.join(nextDir, 'build-manifest.json'), 'utf8'))
  const root = [...(buildManifest.rootMainFiles ?? []), ...(buildManifest.polyfillFiles ?? [])]
  const sizes = {}
  for (const route of TRACKED_ROUTES) {
    const manifest = readManifest(route)
    if (!manifest) continue
    const files = new Set([...root, ...entriesFor(route, manifest)])
    let total = 0
    for (const f of files) total += gzipSize(f)
    sizes[route] = Math.round(total / 1024)
  }
  return sizes
}

function main() {
  if (!fs.existsSync(path.join(nextDir, 'build-manifest.json'))) {
    console.error('No build found. Run `bun run build` first.')
    process.exit(1)
  }
  const sizes = measure()
  const mode = process.argv.includes('--write') ? 'write' : process.argv.includes('--report') ? 'report' : 'check'
  if (mode === 'write') {
    const budget = Object.fromEntries(Object.entries(sizes).map(([r, kb]) => [r, Math.ceil(kb * HEADROOM)]))
    fs.writeFileSync(budgetFile, JSON.stringify(budget, null, 2) + '\n')
    console.log(`Wrote ${budgetFile}`)
  }
  const budget = fs.existsSync(budgetFile) ? JSON.parse(fs.readFileSync(budgetFile, 'utf8')) : {}
  let over = 0
  console.log('First-load JS (gzip)                                         size   budget')
  for (const [route, kb] of Object.entries(sizes)) {
    const limit = budget[route]
    const flag = limit && kb > limit ? '  OVER' : ''
    if (flag) over++
    console.log(`${route.padEnd(60)} ${String(kb).padStart(5)} KB ${limit ? String(limit).padStart(5) + ' KB' : '      -'}${flag}`)
  }
  const missing = TRACKED_ROUTES.filter((r) => !(r in sizes))
  if (missing.length) console.log(`Not in this build (skipped): ${missing.join(', ')}`)
  if (over && mode === 'check') {
    console.error(`\n${over} route(s) over budget. Trim the import, or raise the budget in scripts/js-budget.json and say why in the PR.`)
    process.exit(1)
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) main()
