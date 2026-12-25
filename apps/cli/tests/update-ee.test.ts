import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

// Isolated file: unit-test the shared EE/Community upgrade helpers and the
// updateEnterprise command. docker.js + health.js are mocked so the alembic /
// login / pull / start steps are programmable. The pg_dump backup writes a real
// file (dockerExecToFile for an in-container db, spawnSync into the output fd
// for an external one) so the size check and gzip step run for real.
const ctl = vi.hoisted(() => ({
  composeExec: '' as string | (() => string),
  loginThrows: false, pullThrows: false, upThrows: false, upRetryCb: false,
  eeReady: 'ee' as string,
  calls: [] as string[], // compose exec commands and the readiness wait, in order
}))
const cp = vi.hoisted(() => ({ cid: 'abc123', dumpBytes: 4096 }))
import { expectMode } from './platform.js'
vi.mock('../src/services/docker.js', () => ({
  dockerComposeExec: (_cwd: string, _svc: string, cmd: string) => {
    ctl.calls.push(cmd)
    return typeof ctl.composeExec === 'function' ? ctl.composeExec() : ctl.composeExec
  },
  dockerComposeRun: (_cwd: string, _svc: string, _cmd: string) =>
    typeof ctl.composeExec === 'function' ? ctl.composeExec() : ctl.composeExec,
  composeServiceContainer: () => cp.cid,
  dockerExecToFile: (_c: string, _cmd: string[], out: string) => fs.writeFileSync(out, Buffer.alloc(cp.dumpBytes, 65)),
  dockerComposeStop: () => {},
  dockerComposeUp: () => {},
  dockerLogout: () => {},
  dockerLogin: () => { if (ctl.loginThrows) { const e = new Error('denied') as Error & { stderr?: string }; e.stderr = 'unauthorized'; throw e } },
  dockerComposePull: () => { if (ctl.pullThrows) throw new Error('manifest unknown') },
  dockerComposeUpRetry: (_d: string, _n: number, cb: (n: number) => void) => {
    if (ctl.upRetryCb) cb(1)
    if (ctl.upThrows) throw new Error('compose up failed')
  },
}))
vi.mock('../src/services/health.js', () => ({ waitForEeReady: async () => { ctl.calls.push('ready?'); return ctl.eeReady } }))

// External-DB dump: `docker run ... pg_dump` with stdout pointed at the output file
vi.mock('node:child_process', () => ({
  spawnSync: vi.fn((_f: string, _a: string[], opts: { stdio: [unknown, number, unknown] }) => {
    fs.writeSync(opts.stdio[1], Buffer.alloc(cp.dumpBytes, 65))
    return { status: 0 }
  }),
}))

const IN_CONTAINER_COMPOSE = 'name: learnhouse-dep1\nservices:\n  db:\n    image: pg\n  api:\n    image: api\n'
const EXTERNAL_COMPOSE = 'name: learnhouse-dep1\nservices:\n  api:\n    image: api\n'

import {
  readEnvVar, setEnvVar, isExternalDbInstall, backupDatabase,
  ensureAlembicBaseline, runAlembicUpgrade, updateEnterprise, eeRegistriesInUse,
} from '../src/commands/update-ee.js'

const LAYOUT = { appService: 'api', alembicCwd: '/app', dbService: 'db' }
const ui = { log: () => {}, ok: () => {}, warn: () => {} }

class ProcessExit extends Error { code: number; constructor(c: number) { super(`exit ${c}`); this.code = c } }

describe('update-ee shared upgrade helpers', () => {
  let dir: string
  beforeEach(() => {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lh-uee-'))
    ctl.composeExec = ''; ctl.loginThrows = false; ctl.pullThrows = false
    ctl.upThrows = false; ctl.upRetryCb = false; ctl.eeReady = 'ee'; ctl.calls = []
    cp.cid = 'abc123'; cp.dumpBytes = 4096
    vi.spyOn(console, 'log').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(process, 'exit').mockImplementation(((c?: number) => { throw new ProcessExit(c ?? 0) }) as never)
  })
  afterEach(() => { fs.rmSync(dir, { recursive: true, force: true }); vi.restoreAllMocks() })

  it('readEnvVar returns undefined when there is no .env', () => {
    expect(readEnvVar(dir, 'ANY')).toBeUndefined() // line 28
  })

  it('readEnvVar strips surrounding quotes', () => {
    fs.writeFileSync(path.join(dir, '.env'), "A='quoted'\nB=\"dq\"\nC=plain\n")
    expect(readEnvVar(dir, 'A')).toBe('quoted')
    expect(readEnvVar(dir, 'B')).toBe('dq')
    expect(readEnvVar(dir, 'C')).toBe('plain')
  })

  it('setEnvVar replaces an existing key and appends a new one', () => {
    fs.writeFileSync(path.join(dir, '.env'), 'EE_IMAGE_TAG=prod\n')
    setEnvVar(dir, 'EE_IMAGE_TAG', 'v2') // replace branch (38)
    setEnvVar(dir, 'NEW_KEY', 'x')        // append branch (40)
    const env = fs.readFileSync(path.join(dir, '.env'), 'utf-8')
    expect(env).toContain('EE_IMAGE_TAG=v2')
    expect(env).toContain('NEW_KEY=x')
  })

  it('backupDatabase dumps an in-container database', async () => {
    fs.writeFileSync(path.join(dir, '.env'), 'LEARNHOUSE_DOMAIN=localhost\n')
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), IN_CONTAINER_COMPOSE)
    expect(isExternalDbInstall(dir)).toBe(false)
    const out = await backupDatabase({ installDir: dir } as never, LAYOUT, ui)
    expect(out).toMatch(/db-pre-upgrade-.*\.sql\.gz$/)
    expect(fs.existsSync(out)).toBe(true)
    expectMode(out, 0o600)
    expectMode(path.dirname(out), 0o700)
  })

  it('backupDatabase warns and still backs up when backups/ belongs to another user', async () => {
    fs.writeFileSync(path.join(dir, '.env'), 'LEARNHOUSE_DOMAIN=localhost\n')
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), IN_CONTAINER_COMPOSE)
    const backupsDir = path.join(dir, 'backups')
    const realChmod = fs.chmodSync
    vi.spyOn(fs, 'chmodSync').mockImplementation(((target: fs.PathLike, mode: fs.Mode) => {
      if (String(target) === backupsDir) {
        throw Object.assign(new Error('operation not permitted'), { code: 'EPERM' })
      }
      return realChmod(target, mode)
    }) as typeof fs.chmodSync)
    const warn = vi.fn()
    const out = await backupDatabase({ installDir: dir } as never, LAYOUT, { ...ui, warn })
    expect(fs.existsSync(out)).toBe(true)
    expectMode(out, 0o600)
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('EPERM'))
  })

  it('backupDatabase dumps an external database via the app container network', async () => {
    fs.writeFileSync(path.join(dir, '.env'),
      'LEARNHOUSE_SQL_CONNECTION_STRING=postgresql://u:p@host:5432/lh\n')
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), EXTERNAL_COMPOSE)
    expect(isExternalDbInstall(dir)).toBe(true)
    const out = await backupDatabase({ installDir: dir } as never, LAYOUT, ui) // 69-81
    expect(fs.existsSync(out)).toBe(true)
  })

  it('backupDatabase throws when the app container is not running (external)', async () => {
    fs.writeFileSync(path.join(dir, '.env'),
      'LEARNHOUSE_SQL_CONNECTION_STRING=postgresql://u:p@host:5432/lh\n')
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), EXTERNAL_COMPOSE)
    cp.cid = '' // compose ps -q returns nothing → not running
    await expect(backupDatabase({ installDir: dir } as never, LAYOUT, ui)).rejects.toThrow(/not running/)
  })

  it('backupDatabase throws when the produced dump looks empty', async () => {
    fs.writeFileSync(path.join(dir, '.env'), 'LEARNHOUSE_DOMAIN=localhost\n')
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), IN_CONTAINER_COMPOSE)
    cp.dumpBytes = 10 // < 100 bytes → "looks empty"
    await expect(backupDatabase({ installDir: dir } as never, LAYOUT, ui)).rejects.toThrow(/looks empty/)
    expect(fs.readdirSync(path.join(dir, 'backups'))).toEqual([]) // no partial dump left behind
  })

  it('a Community .env (SQL string pointing at db) is not an external database', () => {
    fs.writeFileSync(path.join(dir, '.env'), 'LEARNHOUSE_SQL_CONNECTION_STRING=postgresql://learnhouse:x@db:5432/learnhouse\n')
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), IN_CONTAINER_COMPOSE)
    expect(isExternalDbInstall(dir)).toBe(false)
  })

  it('ensureAlembicBaseline reports a present baseline when already stamped', () => {
    ctl.composeExec = 'abc12345 (head)\n' // current → a revision present (112 → 118)
    fs.writeFileSync(path.join(dir, '.env'), 'X=1\n')
    expect(() => ensureAlembicBaseline(dir, LAYOUT, ui)).not.toThrow()
  })

  it('ensureAlembicBaseline stamps the baseline when the DB is unstamped', () => {
    ctl.composeExec = '' // current empty → not stamped → stamp heads (114-116)
    expect(() => ensureAlembicBaseline(dir, LAYOUT, ui)).not.toThrow()
  })

  it('ensureAlembicBaseline warns and continues when alembic errors', () => {
    ctl.composeExec = () => { throw new Error('container down') } // catch (121)
    expect(() => ensureAlembicBaseline(dir, LAYOUT, ui)).not.toThrow()
  })

  it('runAlembicUpgrade is a no-op when the DB is already at head', () => {
    ctl.composeExec = 'abc12345 (head)\n' // every current rev is a head (139-141)
    expect(runAlembicUpgrade(dir, LAYOUT, ui)).toBe(true)
  })

  it('runAlembicUpgrade applies migrations when the DB has a tracked revision', () => {
    let call = 0
    ctl.composeExec = () => {
      call++
      if (call === 1) return 'abc12345\n' // current: a revision, not a head
      return 'Running upgrade abc -> def\nRunning upgrade def -> ghi\n' // upgrade output (168-170)
    }
    expect(runAlembicUpgrade(dir, LAYOUT, ui)).toBe(true)
  })

  it('runAlembicUpgrade upgrades a fresh (unstamped) DB', () => {
    let call = 0
    ctl.composeExec = () => {
      call++
      if (call === 1) return '' // current: no revisions → create_all bootstrap (149)
      return 'Running upgrade base -> abc\n' // upgrade heads succeeds (151-154)
    }
    expect(runAlembicUpgrade(dir, LAYOUT, ui)).toBe(true)
  })

  it('runAlembicUpgrade stamps the PREVIOUS heads when create_all tables already exist', () => {
    let call = 0
    ctl.composeExec = () => {
      call++
      if (call === 1) return '' // no revisions
      if (call === 2) { const e = new Error('relation "x" already exists') as Error & { stderr: Buffer }; e.stderr = Buffer.from('already exists'); throw e } // 155-162
      return '' // stamp <previous heads>, then upgrade heads
    }
    expect(runAlembicUpgrade(dir, LAYOUT, ui, ['aaaa1111'])).toBe(true)
  })

  it('runAlembicUpgrade refuses to stamp the new heads when the previous revision is unknown', () => {
    const cmds: string[] = []
    let call = 0
    ctl.composeExec = () => {
      call++
      if (call === 1) return ''
      if (call === 2) { const e = new Error('exists') as Error & { stderr: Buffer }; e.stderr = Buffer.from('DuplicateTable'); throw e }
      cmds.push('unexpected')
      return ''
    }
    // Stamping at the new heads would mark every column migration as applied
    // without running it, so this must fail instead.
    expect(runAlembicUpgrade(dir, LAYOUT, ui)).toBe(false)
    expect(cmds).toEqual([])
  })

  it('runAlembicUpgrade returns false on a genuine migration error', () => {
    let call = 0
    ctl.composeExec = () => {
      call++
      if (call === 1) return '' // no revisions
      const e = new Error('boom') as Error & { stderr: Buffer }; e.stderr = Buffer.from('syntax error'); throw e // not "already exists" → rethrow → outer catch (172-178)
    }
    expect(runAlembicUpgrade(dir, LAYOUT, ui)).toBe(false)
  })
})

describe('updateEnterprise command', () => {
  let home: string
  let dir: string
  let origHome: string | undefined
  const cfg = () => ({
    version: '1.4.0', deploymentId: 'dep1', createdAt: '2026-01-01T00:00:00Z',
    installDir: dir, domain: 'learn.school.dev', httpPort: 443,
    useHttps: true, autoSsl: true, useExternalDb: false, orgSlug: 'default',
    edition: 'enterprise', eeTenancy: 'single',
  }) as never

  beforeEach(() => {
    home = fs.mkdtempSync(path.join(os.tmpdir(), 'lh-uec-'))
    dir = path.join(home, 'ee')
    fs.mkdirSync(dir, { recursive: true })
    fs.writeFileSync(path.join(dir, '.env'),
      'EE_IMAGE_TAG=prod\nLEARNHOUSE_LICENSE_KEY=lh_live_TESTKEY\nLEARNHOUSE_DOMAIN=learn.school.dev\n')
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), 'name: learnhouse-dep1\nservices:\n  api:\n')
    origHome = process.env.HOME
    process.env.HOME = home
    ctl.composeExec = 'abc12345 (head)\n' // alembic already at head → migrations no-op
    ctl.loginThrows = false; ctl.pullThrows = false; ctl.upThrows = false; ctl.upRetryCb = false; ctl.eeReady = 'ee'; ctl.calls = []
    cp.cid = 'abc123'; cp.dumpBytes = 4096
    vi.spyOn(console, 'log').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(process, 'exit').mockImplementation(((c?: number) => { throw new ProcessExit(c ?? 0) }) as never)
  })
  afterEach(() => {
    if (origHome === undefined) delete process.env.HOME; else process.env.HOME = origHome
    fs.rmSync(home, { recursive: true, force: true })
    vi.restoreAllMocks()
  })

  it('runs the full enterprise upgrade and applies migrations', async () => {
    await expect(updateEnterprise(cfg(), { interactive: false, backup: true, migrate: true })).resolves.toBeUndefined()
  })

  it.each([
    ['comes up without its license active', 'oss', 'license not active'],
    ['never becomes ready', 'timeout', 'Could not confirm EE mode'],
  ])('exits 1 when the API %s, after the migrations and collation refresh', async (_label, state, reason) => {
    ctl.eeReady = state
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), IN_CONTAINER_COMPOSE)

    await expect(updateEnterprise(cfg(), { interactive: false, backup: true, migrate: true })).rejects.toMatchObject({ code: 1 })

    const afterReady = ctl.calls.slice(ctl.calls.indexOf('ready?') + 1)
    expect(afterReady.some((c) => c.includes('alembic current'))).toBe(true)
    expect(afterReady.some((c) => c.includes('pg_database'))).toBe(true)
    const out = [...vi.mocked(console.log).mock.calls, ...vi.mocked(console.warn).mock.calls].map((c) => String(c[0])).join('\n')
    expect(out).toContain(reason)
    expect(out).toContain('Rollback: EE_IMAGE_TAG=prod')
    expect(out).not.toContain('LearnHouse Enterprise upgraded')
  })

  it('exits 1 on an API that is not ready with --no-migrate too', async () => {
    ctl.eeReady = 'timeout'
    await expect(updateEnterprise(cfg(), { interactive: false, backup: false, migrate: false })).rejects.toMatchObject({ code: 1 })
  })

  it('aborts when the registry login fails', async () => {
    ctl.loginThrows = true // 225
    await expect(updateEnterprise(cfg(), { interactive: true, backup: false, migrate: false })).rejects.toBeInstanceOf(ProcessExit)
  })

  it('reverts the image tag and aborts when the pull fails', async () => {
    ctl.pullThrows = true // 229
    await expect(updateEnterprise(cfg(), { interactive: false, backup: false, migrate: false })).rejects.toBeInstanceOf(ProcessExit)
    expect(fs.readFileSync(path.join(dir, '.env'), 'utf-8')).toContain('EE_IMAGE_TAG=prod') // tag reverted
  })

  it('surfaces the retry notice and aborts when the stack fails to start', async () => {
    ctl.upRetryCb = true; ctl.upThrows = true // 232-233
    await expect(updateEnterprise(cfg(), { interactive: true, backup: false, migrate: false })).rejects.toBeInstanceOf(ProcessExit)
  })

  it('exits when the post-upgrade migration fails', async () => {
    let call = 0
    ctl.composeExec = () => { // make runAlembicUpgrade fail
      call++
      if (call === 1) return '' // no revisions
      const e = new Error('boom') as Error & { stderr: Buffer }; e.stderr = Buffer.from('syntax error'); throw e
    }
    await expect(updateEnterprise(cfg(), { interactive: false, backup: false, migrate: true })).rejects.toBeInstanceOf(ProcessExit) // 240-242
  })

  it('aborts when the pre-upgrade backup fails', async () => {
    cp.dumpBytes = 5 // dump too small → backupDatabase throws → die (215)
    await expect(updateEnterprise(cfg(), { interactive: false, backup: true, migrate: false })).rejects.toBeInstanceOf(ProcessExit)
  })

  it('exits when the license key is missing from .env', async () => {
    fs.writeFileSync(path.join(dir, '.env'), 'EE_IMAGE_TAG=prod\n') // no license (223)
    await expect(updateEnterprise(cfg(), { interactive: false, backup: false, migrate: false })).rejects.toBeInstanceOf(ProcessExit)
  })
})

describe('eeRegistriesInUse', () => {
  let d: string
  beforeEach(() => { d = fs.mkdtempSync(path.join(os.tmpdir(), 'lh-reg-')) })
  afterEach(() => { fs.rmSync(d, { recursive: true, force: true }) })
  const compose = (body: string) => fs.writeFileSync(path.join(d, 'docker-compose.yml'), body)

  it('keeps the legacy host for installs made before the move', () => {
    compose('services:\n  api:\n    image: images.learnhouse.app/enterprise-backend:${EE_IMAGE_TAG:-prod}\n')
    expect(eeRegistriesInUse(d)).toEqual(['images.learnhouse.app'])
  })

  it('uses the new host for new installs', () => {
    compose('services:\n  web:\n    image: "container-images.learnhouse.app/enterprise-frontend:prod"\n')
    expect(eeRegistriesInUse(d)).toEqual(['container-images.learnhouse.app'])
  })

  it('returns every host when a compose mixes them', () => {
    compose('services:\n  api:\n    image: images.learnhouse.app/enterprise-backend:prod\n  collab:\n    image: container-images.learnhouse.app/enterprise-collab:prod\n')
    expect(eeRegistriesInUse(d).sort()).toEqual(['container-images.learnhouse.app', 'images.learnhouse.app'])
  })

  it('falls back to the default registry without EE images or a compose file', () => {
    expect(eeRegistriesInUse(d)).toEqual(['container-images.learnhouse.app'])
    compose('services:\n  db:\n    image: pgvector/pgvector:pg16\n')
    expect(eeRegistriesInUse(d)).toEqual(['container-images.learnhouse.app'])
  })
})
