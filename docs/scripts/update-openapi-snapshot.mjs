#!/usr/bin/env node
// Refresh the OpenAPI snapshot the API reference is built from.
//
// The API serves /openapi.json in development mode only, so point this at a
// local API, or at a file holding the output of `app.openapi()`.
//
// Usage: node scripts/update-openapi-snapshot.mjs [base-url | file.json]

import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { groupForTag } from '../lib/reference/config.js'

const here = path.dirname(fileURLToPath(import.meta.url))
const dest = path.join(here, '../lib/reference/openapi.snapshot.json')
const sdkDir = path.join(here, '../../packages/sdk')
const METHODS = ['get', 'head', 'post', 'put', 'patch', 'delete']

const readJson = async (file) => JSON.parse(await readFile(file, 'utf8'))

async function loadSpec(source) {
  if (!/^https?:/.test(source)) return readJson(source)
  const url = `${source.replace(/\/$/, '')}/openapi.json`
  const res = await fetch(url)
  if (!res.ok) throw new Error(`Failed to fetch ${url}: ${res.status} (is the API in development mode?)`)
  return res.json()
}

/**
 * Keep what is public: endpoints of a documented group, and those the SDK
 * publishes. Then drop the schemas nothing refers to any more.
 */
function publicSpec(spec, sdkSpecs) {
  const inSdk = (route, method) => sdkSpecs.some((s) => s.paths[route]?.[method])
  const paths = {}
  for (const [route, item] of Object.entries(spec.paths)) {
    const kept = METHODS.filter(
      (method) => item[method] && (groupForTag(item[method].tags?.[0]) || inSdk(route, method)),
    )
    if (kept.length) paths[route] = Object.fromEntries(kept.map((method) => [method, item[method]]))
  }

  const all = spec.components?.schemas ?? {}
  const used = new Set()
  const visit = (node) => {
    if (!node || typeof node !== 'object') return
    const name = typeof node.$ref === 'string' && node.$ref.replace('#/components/schemas/', '')
    if (name && all[name] && !used.has(name)) {
      used.add(name)
      visit(all[name])
    }
    Object.values(node).forEach(visit)
  }
  visit(paths)
  const schemas = Object.fromEntries(Object.entries(all).filter(([name]) => used.has(name)))
  return { ...spec, paths, components: { ...spec.components, schemas } }
}

const source = process.argv[2] || process.env.LEARNHOUSE_API_URL || 'http://localhost:1338'
const spec = publicSpec(
  await loadSpec(source),
  await Promise.all(['openapi.json', 'openapi.admin.json'].map((f) => readJson(path.join(sdkDir, f)))),
)
await writeFile(dest, JSON.stringify(spec))
console.log(`Wrote ${dest} (${spec.info?.title} v${spec.info?.version}, ${Object.keys(spec.paths).length} paths)`)
