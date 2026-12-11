/**
 * Sign-up rate limit handling for the suite's own instance.
 *
 * The API allows 10 sign-ups per hour from one address. A full run creates far
 * more students than that from a single machine, so before each new student we
 * clear the sign-up counter in the instance's Redis. This only ever touches an
 * instance the suite can reach with `docker exec`:
 *  - the one global-setup booted (its Redis container is named after the
 *    deployment id in ~/.learnhouse/<install>/learnhouse.config.json), or
 *  - the container named in E2E_REDIS_CONTAINER, for an instance you started
 *    yourself and pointed the suite at with E2E_BASE_URL.
 * Anywhere else it does nothing, and the API's limit applies as usual.
 */
import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { INSTALL_NAME, SKIP_BOOT } from './instance'

let _container: string | null | undefined

function redisContainer(): string | null {
  if (_container !== undefined) return _container
  _container = null
  if (process.env.E2E_REDIS_CONTAINER) {
    _container = process.env.E2E_REDIS_CONTAINER
  } else if (!SKIP_BOOT) {
    const config = join(homedir(), '.learnhouse', INSTALL_NAME, 'learnhouse.config.json')
    if (existsSync(config)) {
      try {
        const id = JSON.parse(readFileSync(config, 'utf-8')).deploymentId
        if (typeof id === 'string' && id) _container = `learnhouse-redis-${id}`
      } catch {
        // Unreadable config: leave the limit alone.
      }
    }
  }
  return _container
}

/** Clear the sign-up counters on the suite's instance. Returns false if it could not. */
export function resetSignupRateLimit(): boolean {
  const container = redisContainer()
  if (!container) return false
  const scan = spawnSync(
    'docker',
    ['exec', container, 'redis-cli', '--scan', '--pattern', 'rate_limit:signup:*'],
    { encoding: 'utf-8' },
  )
  if (scan.status !== 0) return false
  const keys = scan.stdout
    .split('\n')
    .map((k) => k.trim())
    .filter(Boolean)
  if (keys.length === 0) return true
  const del = spawnSync('docker', ['exec', container, 'redis-cli', 'DEL', ...keys], {
    encoding: 'utf-8',
  })
  return del.status === 0
}
